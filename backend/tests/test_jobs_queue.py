"""The durable job queue: claims, retries, leases and what happens at the end."""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import app.workers.handlers  # noqa: F401 - registers the real handlers
import pytest
from _graph_helpers import DEFAULT_PASSAGES
from app.models.documents import DocumentProcessingState, SegmentationStatus
from app.models.job import Job, JobStatus
from app.models.knowledge import (
    Concept,
    GraphBuild,
    GraphVersion,
    Source,
    SourceDocument,
    SourcePassage,
)
from app.services import jobs
from app.services.documents.ocr_pipeline import DocumentOcrPipeline
from app.services.documents.pipeline import DocumentPipeline
from app.services.documents.purge import DocumentPurgePipeline
from app.services.documents.segmentation_pipeline import DocumentSegmentationPipeline
from app.services.knowledge import graph_service


@pytest.fixture()
def handle(monkeypatch):
    """Register a handler for the ``test.job`` type, for this test only."""

    def register(handler):
        monkeypatch.setitem(jobs._HANDLERS, "test.job", handler)

    return register


def _enqueue(session, job_type="test.job", **payload) -> str:
    job = jobs.enqueue(session, job_type=job_type, payload=payload)
    session.commit()
    return job.id


def _job(session, job_id) -> Job:
    session.expire_all()
    return session.get(Job, job_id)


def _make_due(session, job_id) -> None:
    """Skip the retry delay."""
    _job(session, job_id).available_at = datetime.now(timezone.utc)
    session.commit()


def _abandon(session, job_id, *, attempts: int) -> None:
    """What a worker that died an hour ago leaves behind."""
    job = _job(session, job_id)
    job.status = JobStatus.running.value
    job.attempts = attempts
    job.started_at = datetime.now(timezone.utc) - timedelta(hours=1)
    session.commit()


def _take_over(session_factory, job_id) -> None:
    """Another worker reclaims and claims the job while this one still runs."""
    with session_factory() as other:
        job = other.get(Job, job_id)
        job.started_at = job.started_at + timedelta(minutes=10)
        job.attempts += 1
        other.commit()


# --- retries ----------------------------------------------------------------


def test_a_job_that_always_fails_dies_after_max_attempts(
    db_session, session_factory, handle
):
    runs = []

    def fail(session, job):
        runs.append(job.attempts)
        raise RuntimeError("boom")

    handle(fail)
    job_id = _enqueue(db_session)
    for expected in (JobStatus.pending, JobStatus.pending, JobStatus.dead):
        with pytest.raises(RuntimeError):
            jobs.run_once(session_factory)
        assert _job(db_session, job_id).status == expected.value
        _make_due(db_session, job_id)

    assert runs == [1, 2, 3]
    assert jobs.run_once(session_factory) is None
    assert "boom" in _job(db_session, job_id).error


def test_a_permanent_error_is_not_retried(db_session, session_factory, handle):
    def fail(session, job):
        raise jobs.PermanentJobError("bad input")

    handle(fail)
    job_id = _enqueue(db_session)
    jobs.run_once(session_factory)
    job = _job(db_session, job_id)
    assert (job.status, job.attempts, job.error) == ("dead", 1, "bad input")


def test_a_worker_crash_counts_as_an_attempt(db_session, session_factory, handle):
    """A job that kills its worker must run out of attempts too."""

    def crash(session, job):
        raise KeyboardInterrupt

    handle(crash)
    job_id = _enqueue(db_session)
    with pytest.raises(KeyboardInterrupt):
        jobs.run_once(session_factory)
    job = _job(db_session, job_id)
    assert (job.status, job.attempts) == (JobStatus.running.value, 1)


# --- leases -----------------------------------------------------------------


def test_an_expired_lease_is_retried_until_attempts_run_out(db_session):
    job_id = _enqueue(db_session)
    _abandon(db_session, job_id, attempts=1)
    assert jobs.reclaim_expired(db_session, lease_seconds=300) == [job_id]
    assert _job(db_session, job_id).status == JobStatus.pending.value

    _abandon(db_session, job_id, attempts=3)
    assert jobs.reclaim_expired(db_session, lease_seconds=300) == [job_id]
    assert _job(db_session, job_id).status == JobStatus.dead.value


def test_a_job_that_outlives_its_lease_is_not_given_away(
    db_session, session_factory, handle
):
    reclaimed = []

    def slow(session, job):
        time.sleep(2.5)
        with session_factory() as other:
            reclaimed.extend(jobs.reclaim_expired(other, lease_seconds=1))

    handle(slow)
    job_id = _enqueue(db_session)
    jobs.run_once(session_factory, lease_seconds=1)
    assert reclaimed == []
    assert _job(db_session, job_id).status == JobStatus.succeeded.value


def test_a_hung_job_loses_its_lease_eventually(
    db_session, session_factory, handle, monkeypatch
):
    monkeypatch.setattr(jobs, "_max_run_seconds", lambda: 0)
    reclaimed = []

    def hang(session, job):
        time.sleep(1.5)
        with session_factory() as other:
            reclaimed.extend(jobs.reclaim_expired(other, lease_seconds=1))

    handle(hang)
    job_id = _enqueue(db_session)
    jobs.run_once(session_factory, lease_seconds=1)
    assert reclaimed == [job_id]


@pytest.mark.parametrize("error", [RuntimeError, jobs.PermanentJobError])
def test_a_worker_that_lost_its_lease_cannot_record_a_failure(
    db_session, session_factory, handle, error
):
    def lose_then_fail(session, job):
        _take_over(session_factory, job.id)
        raise error("late")

    handle(lose_then_fail)
    job_id = _enqueue(db_session)
    try:
        jobs.run_once(session_factory)
    except RuntimeError:
        pass
    job = _job(db_session, job_id)
    assert (job.status, job.attempts, job.error) == ("running", 2, None)


@pytest.mark.parametrize(
    "pipeline",
    [
        DocumentPipeline,
        DocumentOcrPipeline,
        DocumentSegmentationPipeline,
        DocumentPurgePipeline,
    ],
)
def test_document_pipelines_notice_a_lost_lease(db_session, session_factory, pipeline):
    job_id = _enqueue(db_session)
    job = jobs.claim_next(db_session)
    db_session.commit()
    run = pipeline(db_session, job)
    assert run._still_owns_lease() is True
    _take_over(session_factory, job_id)
    assert run._still_owns_lease() is False


# --- work whose job died with its worker -------------------------------------


def _document(session, **fields) -> SourceDocument:
    source = Source(source_type="user_upload", title="Uploads")
    session.add(source)
    session.flush()
    document = SourceDocument(
        source_id=source.id,
        title="scan.png",
        media_type="image/png",
        content_hash="a" * 64,
        size_bytes=1,
        status="pending",
        **fields,
    )
    session.add(document)
    session.commit()
    return document


@pytest.mark.parametrize(
    ("job_type", "state"),
    [("document.process", "preprocessing"), ("document.ocr", "ocr_processing")],
)
def test_a_dead_document_job_marks_the_document_failed(db_session, job_type, state):
    document = _document(db_session, processing_state=state)
    job_id = _enqueue(db_session, job_type, document_id=document.id)
    document.last_job_id = job_id
    db_session.commit()
    _abandon(db_session, job_id, attempts=3)

    jobs.reclaim_expired(db_session, lease_seconds=300)
    db_session.commit()
    db_session.expire_all()
    assert document.processing_state == DocumentProcessingState.failed.value
    assert document.error_category
    assert document.error_detail


def test_a_dead_job_leaves_a_document_that_moved_on_alone(db_session):
    document = _document(db_session, processing_state="deletion_pending")
    job_id = _enqueue(db_session, "document.ocr", document_id=document.id)
    document.last_job_id = job_id
    db_session.commit()
    _abandon(db_session, job_id, attempts=3)

    jobs.reclaim_expired(db_session, lease_seconds=300)
    db_session.commit()
    db_session.expire_all()
    assert document.processing_state == "deletion_pending"


def test_a_dead_segmentation_job_marks_segmentation_failed(db_session):
    document = _document(
        db_session, processing_state="completed", segmentation_status="processing"
    )
    job_id = _enqueue(db_session, "document.segment", document_id=document.id)
    document.last_segment_job_id = job_id
    db_session.commit()
    _abandon(db_session, job_id, attempts=3)

    jobs.reclaim_expired(db_session, lease_seconds=300)
    db_session.commit()
    db_session.expire_all()
    assert document.segmentation_status == SegmentationStatus.failed.value
    assert document.processing_state == "completed"


# --- graph builds -----------------------------------------------------------


def _start_build(client, headers, db_session, passages=DEFAULT_PASSAGES) -> dict:
    topic = client.post(
        "/api/v1/topics", json={"name": "Python Decorators"}, headers=headers
    ).json()
    if passages:
        document = _document(db_session, topic_id=topic["id"])
        for index, passage in enumerate(passages):
            db_session.add(
                SourcePassage(
                    document_id=document.id,
                    locator=f"passage:{index}",
                    text=passage,
                    content_hash=str(index),
                )
            )
        db_session.commit()
    started = client.post(f"/api/v1/topics/{topic['id']}/builds", headers=headers)
    assert started.status_code == 202, started.text
    return {**started.json(), "topic_id": topic["id"]}


def _build_status(client, headers, build: dict) -> dict:
    response = client.get(
        f"/api/v1/topics/{build['topic_id']}/builds/{build['build_id']}",
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_a_finished_build_is_reported_as_succeeded(
    client, auth_headers, db_session, session_factory
):
    build = _start_build(client, auth_headers, db_session)
    assert _build_status(client, auth_headers, build)["status"] == "queued"

    jobs.run_once(session_factory)

    status = _build_status(client, auth_headers, build)
    assert status["status"] == "succeeded"
    assert status["started_at"] and status["finished_at"]
    assert db_session.query(GraphBuild).count() == 1
    assert db_session.query(GraphVersion).one().build_id == build["build_id"]


def test_a_build_without_sources_fails_once_and_says_why(
    client, auth_headers, db_session, session_factory
):
    build = _start_build(client, auth_headers, db_session, passages=None)
    jobs.run_once(session_factory)

    status = _build_status(client, auth_headers, build)
    assert status["status"] == "failed"
    assert "No source passages" in status["error"]
    job = _job(db_session, build["job_id"])
    assert (job.status, job.attempts) == (JobStatus.dead.value, 1)


def test_a_build_that_breaks_midway_publishes_nothing_and_can_recover(
    client, auth_headers, db_session, session_factory, monkeypatch
):
    build = _start_build(client, auth_headers, db_session)
    with monkeypatch.context() as patch:

        def broken(*_args):
            raise RuntimeError("database hiccup")

        patch.setattr(graph_service, "_next_graph_version", broken)
        with pytest.raises(RuntimeError):
            jobs.run_once(session_factory)

    assert db_session.query(Concept).count() == 0
    status = _build_status(client, auth_headers, build)
    assert status["status"] == "queued", "another attempt is still to come"

    _make_due(db_session, build["job_id"])
    jobs.run_once(session_factory)
    status = _build_status(client, auth_headers, build)
    assert (status["status"], status["error"]) == ("succeeded", None)


def test_a_build_whose_worker_died_is_reported_as_failed(
    client, auth_headers, db_session
):
    build = _start_build(client, auth_headers, db_session)
    _abandon(db_session, build["job_id"], attempts=3)
    jobs.reclaim_expired(db_session, lease_seconds=300)
    db_session.commit()

    status = _build_status(client, auth_headers, build)
    assert status["status"] == "failed"
    assert status["error"]
