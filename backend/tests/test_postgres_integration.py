"""PostgreSQL-specific integration tests.

These are skipped on SQLite and run in the CI PostgreSQL job. They cover the
behaviour the SQLite suite cannot prove: row-level locking with ``SKIP
LOCKED``, database-enforced foreign keys/cascades, unique constraints, JSON
storage, timezone-aware timestamps, and transaction rollback.
"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeoutError
from datetime import datetime, timedelta, timezone

import pytest
from app.db import database_dialect
from app.models.job import Job, JobStatus
from app.models.knowledge import Concept, LearningObjective, Topic
from app.models.learning import (
    AssessmentAttempt,
    CriterionResult,
    MasteryEstimate,
    Question,
    Rubric,
)
from app.models.org import Org, OrgMembership
from app.models.retention import RetentionSchedule
from app.models.user import User
from app.schemas.learning import ReviewResolveRequest
from app.services import auth, jobs
from app.services.learning import grading, progress, review
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def _require_postgres(engine):
    if database_dialect(engine) != "postgresql":
        pytest.skip("PostgreSQL-specific test")


def test_dialect_is_postgresql(engine):
    assert database_dialect(engine) == "postgresql"


def test_json_payload_round_trips(db_session):
    job = jobs.enqueue(
        db_session,
        job_type="test.json",
        payload={"nested": {"items": [1, 2, 3]}, "flag": True, "none": None},
    )
    db_session.commit()
    db_session.expire_all()
    stored = db_session.get(Job, job.id)
    assert stored is not None
    assert stored.payload == {"nested": {"items": [1, 2, 3]}, "flag": True, "none": None}


def test_timestamps_are_timezone_aware(db_session):
    job = jobs.enqueue(db_session, job_type="test.tz", payload={})
    db_session.commit()
    db_session.expire_all()
    stored = db_session.get(Job, job.id)
    assert stored is not None
    assert stored.created_at.tzinfo is not None
    assert stored.available_at.tzinfo is not None


def test_foreign_key_cascade_on_org_delete(db_session):
    user = User(email="pg-cascade@example.com", password_hash="x")
    db_session.add(user)
    db_session.flush()
    org = Org(name="Cascade Org", slug="cascade-org")
    db_session.add(org)
    db_session.flush()
    membership = OrgMembership(org_id=org.id, user_id=user.id, role="member")
    db_session.add(membership)
    db_session.commit()

    db_session.delete(org)
    db_session.commit()
    # Detach the identity map so a deleted row is reported as missing rather
    # than raising ObjectDeletedError while SQLAlchemy tries to refresh it.
    db_session.expunge_all()
    assert db_session.get(OrgMembership, membership.id) is None
    # The user is not cascaded by an org delete.
    assert db_session.get(User, user.id) is not None


def test_unique_idempotency_key_enforced_by_database(db_session):
    first = jobs.enqueue(
        db_session, job_type="test.unique", payload={}, idempotency_key="same-key"
    )
    db_session.commit()
    # The helper returns the existing row, so insert a second row directly to
    # prove the database constraint exists rather than relying on application
    # logic.
    db_session.add(
        Job(
            job_type="test.unique",
            payload={},
            status=JobStatus.pending.value,
            max_attempts=3,
            idempotency_key="same-key",
            available_at=datetime.now(timezone.utc),
        )
    )
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()
    db_session.expire_all()
    assert db_session.get(Job, first.id) is not None


def test_skip_locked_allows_two_workers_to_claim_different_jobs(
    session_factory, db_session
):
    first = jobs.enqueue(db_session, job_type="test.lock", payload={"n": 1})
    second = jobs.enqueue(db_session, job_type="test.lock", payload={"n": 2})
    db_session.commit()

    worker_a = session_factory()
    worker_b = session_factory()
    try:
        claimed_a = jobs.claim_next(worker_a)
        assert claimed_a is not None
        # worker_a holds a row lock but has not committed. worker_b must skip
        # that row and claim the next pending job instead of blocking.
        claimed_b = jobs.claim_next(worker_b)
        assert claimed_b is not None
        assert {claimed_a.id, claimed_b.id} == {first.id, second.id}
        assert claimed_a.id != claimed_b.id
    finally:
        worker_a.rollback()
        worker_b.rollback()
        worker_a.close()
        worker_b.close()


def test_expired_lease_is_reclaimable(db_session, session_factory):
    job = jobs.enqueue(db_session, job_type="test.lease", payload={})
    db_session.commit()

    worker = session_factory()
    try:
        claimed = jobs.claim_next(worker)
        assert claimed is not None
        worker.commit()
    finally:
        worker.close()

    db_session.expire_all()
    stored = db_session.get(Job, job.id)
    assert stored is not None
    stored.started_at = datetime.now(timezone.utc) - timedelta(hours=1)
    db_session.commit()

    reclaimed = jobs.reclaim_expired(db_session, lease_seconds=60)
    db_session.commit()
    assert job.id in reclaimed
    db_session.expire_all()
    assert db_session.get(Job, job.id).status == JobStatus.pending.value


def test_transaction_rollback_leaves_no_partial_rows(db_session):
    before = db_session.execute(select(Org)).scalars().all()
    db_session.add(Org(name="Rollback Org", slug="rollback-org"))
    db_session.flush()
    db_session.rollback()
    after = db_session.execute(select(Org)).scalars().all()
    assert len(after) == len(before)


def _signed_in_user(session) -> tuple[User, str]:
    user = User(email="pg-refresh@example.com", password_hash="x")
    session.add(user)
    session.flush()
    token = auth.issue_token_pair(session, user=user).refresh_token
    session.commit()
    return user, token


def test_one_refresh_token_cannot_be_rotated_twice_concurrently(
    db_session, session_factory
):
    _user, token = _signed_in_user(db_session)
    barrier = threading.Barrier(4)

    def rotate() -> bool:
        with session_factory() as session:
            barrier.wait()
            try:
                auth.rotate_refresh_token(session, raw_token=token)
            except auth.RefreshTokenReuseError:
                return False
            session.commit()
            return True

    with ThreadPoolExecutor(4) as pool:
        outcomes = [f.result() for f in [pool.submit(rotate) for _ in range(4)]]
    assert outcomes.count(True) == 1


def test_reuse_revokes_a_descendant_that_is_being_rotated(db_session, session_factory):
    """The revocation must wait for an in-flight rotation, not miss its result."""
    _user, first = _signed_in_user(db_session)
    second = auth.rotate_refresh_token(db_session, raw_token=first).refresh_token
    db_session.commit()

    third = auth.rotate_refresh_token(db_session, raw_token=second).refresh_token

    def replay_first() -> None:
        with session_factory() as session:
            with pytest.raises(auth.RefreshTokenReuseError):
                auth.rotate_refresh_token(session, raw_token=first)
            session.commit()

    with ThreadPoolExecutor(1) as pool:
        replay = pool.submit(replay_first)
        # The replay has to block on the rotation that is still open here.
        with pytest.raises(FutureTimeoutError):
            replay.result(timeout=1)
        db_session.commit()
        replay.result(timeout=10)

    with session_factory() as session:
        with pytest.raises(auth.AuthenticationError):
            auth.rotate_refresh_token(session, raw_token=third)


def _linked_question(session, user, criteria: list[dict]) -> Question:
    topic = Topic(name="Arithmetic", slug="arithmetic", created_by=user.id)
    session.add(topic)
    session.flush()
    concept = Concept(topic_id=topic.id, stable_key="add", canonical_name="Addition")
    session.add(concept)
    session.flush()
    objective = LearningObjective(
        topic_id=topic.id, concept_id=concept.id, statement="Adds"
    )
    session.add(objective)
    session.flush()
    question = Question(
        topic_id=topic.id, objective_id=objective.id, prompt="2 + 2?", checks=[]
    )
    session.add(question)
    session.flush()
    session.add(Rubric(question_id=question.id, version=1, criteria=criteria))
    session.flush()
    return question


def _run_together(*calls) -> list:
    barrier = threading.Barrier(len(calls))

    def run(call):
        barrier.wait()
        return call()

    with ThreadPoolExecutor(len(calls)) as pool:
        return [f.result(timeout=20) for f in [pool.submit(run, c) for c in calls]]


def test_simultaneous_attempts_share_one_mastery_row(db_session, session_factory):
    """``org_id`` is NULL for personal study, so the unique key cannot help."""
    user, _token = _signed_in_user(db_session)
    question = _linked_question(
        db_session,
        user,
        [{"id": "a", "max_points": 1, "check": {"kind": "numeric", "expected": 4}}],
    )
    attempt_ids = []
    for _ in range(4):
        attempt = grading.create_attempt(
            db_session, question_id=question.id, learner_id=user.id, org_id=None
        )
        grading.submit_attempt(db_session, attempt=attempt, response_text="4")
        attempt_ids.append(attempt.id)
    db_session.commit()

    def record(attempt_id):
        with session_factory() as session:
            progress.record_progress(session, session.get(AssessmentAttempt, attempt_id))
            session.commit()

    _run_together(*[lambda a=a: record(a) for a in attempt_ids])
    [estimate] = db_session.execute(select(MasteryEstimate)).scalars().all()
    assert estimate.evidence_count == 4
    assert len(db_session.execute(select(RetentionSchedule)).scalars().all()) == 1


def test_simultaneous_final_reviews_record_progress_once(db_session, session_factory):
    user, _token = _signed_in_user(db_session)
    question = _linked_question(
        db_session,
        user,
        [
            {"id": key, "max_points": 1, "check": {"kind": "prose_evidence"}}
            for key in ("a", "b")
        ],
    )
    attempt = grading.create_attempt(
        db_session, question_id=question.id, learner_id=user.id, org_id=None
    )
    grading.submit_attempt(db_session, attempt=attempt, response_text="Because.")
    db_session.commit()
    result_ids = db_session.execute(select(CriterionResult.id)).scalars().all()
    user_id, attempt_id = user.id, attempt.id

    def resolve(result_id):
        with session_factory() as session:
            review.resolve_review(
                session,
                user=session.get(User, user_id),
                result_id=result_id,
                payload=ReviewResolveRequest(
                    decision="correct", score=1, expected_revision=0
                ),
            )
            session.commit()

    _run_together(*[lambda r=r: resolve(r) for r in result_ids])
    db_session.expire_all()
    assert db_session.get(AssessmentAttempt, attempt_id).review_state == "resolved"
    [estimate] = db_session.execute(select(MasteryEstimate)).scalars().all()
    assert estimate.evidence_count == 1


def test_one_attempt_cannot_be_submitted_twice_at_once(
    client, db_session, session_factory
):
    """Two clicks must not count one answer as two pieces of evidence."""
    credentials = {"email": "double@example.com", "password": "a-strong-enough-pass"}
    client.post("/api/v1/auth/register", json=credentials)
    token = client.post("/api/v1/auth/login", json=credentials).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    user = db_session.execute(
        select(User).where(User.email == credentials["email"])
    ).scalar_one()
    question = _linked_question(
        db_session,
        user,
        [{"id": "a", "max_points": 1, "check": {"kind": "numeric", "expected": 4}}],
    )
    db_session.commit()
    attempt = client.post(
        "/api/v1/assessments", json={"question_id": question.id}, headers=headers
    ).json()

    with session_factory() as other:
        other.execute(
            select(AssessmentAttempt)
            .where(AssessmentAttempt.id == attempt["id"])
            .with_for_update()
        ).scalar_one().status = "graded"
        other.flush()
        with ThreadPoolExecutor(1) as pool:
            second = pool.submit(
                client.post,
                f"/api/v1/assessments/{attempt['id']}/submit",
                json={"response_text": "4"},
                headers=headers,
            )
            with pytest.raises(FutureTimeoutError):
                second.result(timeout=1)
            other.commit()
            assert second.result(timeout=10).status_code == 409


def test_two_workers_do_not_reclaim_the_same_job(db_session, session_factory):
    """The slower one would put a job back that the faster one already runs."""
    db_session.add(
        Job(
            job_type="t",
            payload={},
            status=JobStatus.running.value,
            attempts=1,
            started_at=datetime.now(timezone.utc) - timedelta(hours=1),
        )
    )
    db_session.commit()
    assert len(jobs.reclaim_expired(db_session, lease_seconds=300)) == 1

    def reclaim():
        with session_factory() as other:
            return jobs.reclaim_expired(other, lease_seconds=300)

    with ThreadPoolExecutor(1) as pool:
        second = pool.submit(reclaim)
        try:
            assert second.result(timeout=3) == []
        finally:
            db_session.commit()
