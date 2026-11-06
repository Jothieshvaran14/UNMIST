"""LearnTrace + RubricLens API routes."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ...db import get_db
from ...errors import AuthorizationError, NotFoundError
from ...models.knowledge import LearningObjective, Topic
from ...models.learning import (
    AssessmentAttempt,
    CriterionResult,
    Question,
    Rubric,
)
from ...models.user import User
from ...schemas.common import Page
from ...schemas.learning import (
    AttemptCreateRequest,
    AttemptResponse,
    AttemptSubmitRequest,
    AttemptSummaryResponse,
    CriterionResultResponse,
    DiagnosisCreateRequest,
    DiagnosisResponse,
    MasteryResponse,
    QuestionCreateRequest,
    QuestionResponse,
    QuestionSummaryResponse,
    ReviewResponse,
    ReviewSubmitRequest,
    RubricCreateRequest,
    RubricResponse,
)
from ...security.dependencies import get_current_user, get_membership
from ...security.rbac import role_at_least
from ...services.audit import record_audit
from ...services.knowledge import graph_service
from ...services.learning import diagnosis as diagnosis_service
from ...services.learning import grading as grading_service
from ...services.learning import mastery as mastery_service
from ...services.learning import progress as progress_service
from ...services.retention import scheduling as retention_service

router = APIRouter(tags=["learning"])


def _is_topic_author(session: Session, *, topic: Topic, user: User) -> bool:
    """Whether ``user`` may see a topic's grading material.

    Reading a topic is not the same as authoring its assessments:

      * a personal topic is readable only by its creator, who is therefore its
        author;
      * an organization topic is readable by every member, but only roles at or
        above ``faculty`` may author — a learner must not receive
        ``reference_answer`` or ``checks.expected``, which *are* the answer key.
    """
    if getattr(user, "is_superuser", False):
        return True
    if topic.org_id is None:
        return topic.created_by == user.id
    membership = get_membership(session, user.id, topic.org_id)
    return membership is not None and role_at_least(membership.role, "faculty")


def _question_response(question: Question, *, reference_visible: bool) -> QuestionResponse:
    """Serialise a question, withholding the answer key from learners.

    ``reference_answer`` and ``checks`` stay in the database; they are simply
    not returned unless the caller may author assessments for the topic.
    """
    return QuestionResponse(
        id=question.id,
        topic_id=question.topic_id,
        objective_id=question.objective_id,
        version=question.version,
        prompt=question.prompt,
        question_type=question.question_type,
        reference_answer=question.reference_answer if reference_visible else None,
        checks=list(question.checks or []) if reference_visible else [],
        reference_visible=reference_visible,
        created_at=question.created_at,
    )


def _load_authorized_question(
    session: Session, question_id: str, user: User
) -> Question:
    """Load a question only if ``user`` may access its topic.

    Questions inherit their visibility from the topic they belong to, so the
    authorization decision is delegated to the same canonical rule the topic
    routes use (:func:`graph_service.authorize_topic_access`). Without this
    hop every read below was a bare ``session.get``, letting any authenticated
    caller fetch another tenant's question **including its
    ``reference_answer``** — the grading key.
    """
    question = session.get(Question, question_id)
    if question is None:
        raise NotFoundError("Question not found")
    topic = graph_service.get_topic(session, question.topic_id)
    graph_service.authorize_topic_access(session, topic=topic, user=user)
    return question


def _authorize_rubric_org(*, topic: Topic, payload_org_id: Optional[str]) -> None:
    """Reject a rubric aimed at another organization's question.

    ``authorize_author`` only proves the caller holds an authoring role in
    *their own* organization; it says nothing about the question's topic. If
    the topic is organization-owned it must be the same organization the
    caller claims, otherwise a faculty member in org A could grade org B's
    assessments.
    """
    if topic.org_id is not None and topic.org_id != payload_org_id:
        raise AuthorizationError("Question topic belongs to a different organization")


# ---------------------------------------------------------------------------
# Authoring
# ---------------------------------------------------------------------------
@router.post("/questions", response_model=QuestionResponse, status_code=201)
def create_question(
    payload: QuestionCreateRequest,
    actor: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    progress_service.authorize_author(session, user=actor, org_id=payload.org_id)
    topic = graph_service.get_topic(session, payload.topic_id)
    # The caller must actually be allowed to write into this topic — otherwise
    # an author could attach questions to another tenant's personal topic.
    graph_service.authorize_topic_access(session, topic=topic, user=actor)
    _authorize_rubric_org(topic=topic, payload_org_id=payload.org_id)

    if payload.objective_id:
        objective = session.get(LearningObjective, payload.objective_id)
        if objective is None:
            raise NotFoundError("Learning objective not found")
    else:
        objective = LearningObjective(
            topic_id=topic.id, statement=payload.prompt, created_by=actor.id
        )
        session.add(objective)
        session.flush()

    question = Question(
        topic_id=topic.id,
        objective_id=objective.id,
        prompt=payload.prompt,
        question_type=payload.question_type,
        reference_answer=payload.reference_answer,
        checks=payload.checks,
        created_by=actor.id,
    )
    session.add(question)
    session.flush()
    record_audit(
        session,
        action="learning.question.create",
        actor_id=actor.id,
        org_id=payload.org_id,
        resource_type="question",
        resource_id=question.id,
    )
    session.commit()
    return _question_response(question, reference_visible=True)


@router.get("/questions", response_model=Page[QuestionSummaryResponse])
def list_questions(
    topic_id: Optional[str] = None,
    limit: int = 20,
    offset: int = 0,
    actor: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    """The question catalogue the caller may browse.

    Scoped through the same visibility rule as single-topic reads (personal
    topics only for their creator, organization topics for members), so a
    listing can never reveal another tenant's questions. The payload is
    :class:`QuestionSummaryResponse` — a catalogue entry never includes the
    answer key.
    """
    from ...api.deps import pagination

    page = pagination(limit=limit, offset=offset)
    if topic_id is not None:
        topic = graph_service.get_topic(session, topic_id)
        graph_service.authorize_topic_access(session, topic=topic, user=actor)
        scope = [Question.topic_id == topic.id]
    else:
        scope = [Question.topic_id.in_(graph_service.visible_topic_ids(actor.id))]

    total = int(session.query(Question).where(*scope).count())
    rows = (
        session.query(Question)
        .where(*scope)
        .order_by(Question.created_at.desc(), Question.id.desc())
        .offset(page.offset)
        .limit(page.limit)
        .all()
    )
    return Page.create(
        [QuestionSummaryResponse.model_validate(row) for row in rows],
        total,
        page.limit,
        page.offset,
    )


@router.get("/questions/{question_id}", response_model=QuestionResponse)
def get_question(
    question_id: str,
    actor: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    question = _load_authorized_question(session, question_id, actor)
    topic = graph_service.get_topic(session, question.topic_id)
    return _question_response(
        question, reference_visible=_is_topic_author(session, topic=topic, user=actor)
    )


@router.post("/questions/{question_id}/rubrics", response_model=RubricResponse, status_code=201)
def create_rubric(
    question_id: str,
    payload: RubricCreateRequest,
    actor: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    progress_service.authorize_author(session, user=actor, org_id=payload.org_id)
    question = _load_authorized_question(session, question_id, actor)
    topic = graph_service.get_topic(session, question.topic_id)
    _authorize_rubric_org(topic=topic, payload_org_id=payload.org_id)
    version = 1 + session.query(Rubric).where(Rubric.question_id == question.id).count()
    rubric = Rubric(
        question_id=question.id,
        version=version,
        criteria=[criterion.model_dump() for criterion in payload.criteria],
        created_by=actor.id,
    )
    session.add(rubric)
    session.flush()
    record_audit(
        session,
        action="learning.rubric.create",
        actor_id=actor.id,
        org_id=payload.org_id,
        resource_type="rubric",
        resource_id=rubric.id,
        details={"version": version},
    )
    session.commit()
    return rubric


@router.get("/questions/{question_id}/rubrics", response_model=list[RubricResponse])
def list_rubrics(
    question_id: str,
    actor: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    """Rubric versions for a question, with answer-bearing fields redacted.

    A learner needs the criteria to understand how they will be assessed, but
    ``check.expected`` and ``acceptable_alternatives`` encode the answer. Those
    two fields are returned only to topic authors; everyone else receives the
    criterion id, description, points and partial-credit flag with
    ``checks_visible=false``.
    """
    question = _load_authorized_question(session, question_id, actor)
    topic = graph_service.get_topic(session, question.topic_id)
    reveal_checks = _is_topic_author(session, topic=topic, user=actor)
    rubrics = (
        session.query(Rubric)
        .where(Rubric.question_id == question.id)
        .order_by(Rubric.version.desc())
        .all()
    )
    if reveal_checks:
        return [RubricResponse.model_validate(rubric) for rubric in rubrics]
    return [
        RubricResponse(
            id=rubric.id,
            question_id=rubric.question_id,
            version=rubric.version,
            criteria=[
                {
                    **{key: value for key, value in dict(criterion).items()
                       if key not in {"check", "acceptable_alternatives"}},
                    "check": {},
                    "acceptable_alternatives": [],
                }
                for criterion in (rubric.criteria or [])
            ],
            checks_visible=False,
            created_at=rubric.created_at,
        )
        for rubric in rubrics
    ]


# ---------------------------------------------------------------------------
# Attempts
# ---------------------------------------------------------------------------
@router.post("/assessments", response_model=AttemptResponse, status_code=201)
def create_attempt(
    payload: AttemptCreateRequest,
    actor: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    _load_authorized_question(session, payload.question_id, actor)
    attempt = grading_service.create_attempt(
        session,
        question_id=payload.question_id,
        learner_id=actor.id,
        org_id=payload.org_id,
        idempotency_key=payload.idempotency_key,
    )
    session.commit()
    return _attempt_response(session, attempt)


@router.get("/assessments", response_model=Page[AttemptSummaryResponse])
def list_attempts(
    question_id: Optional[str] = None,
    limit: int = 20,
    offset: int = 0,
    actor: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    """The caller's own attempts, newest first.

    Always scoped to ``learner_id == actor.id``: an attempt carries a learner's
    submitted answer and score, so it is private to that learner. Filtering by
    ``question_id`` lets a question page recover its own history after a
    refresh without reading anyone else's.
    """
    from ...api.deps import pagination

    page = pagination(limit=limit, offset=offset)
    scope = [AssessmentAttempt.learner_id == actor.id]
    if question_id is not None:
        scope.append(AssessmentAttempt.question_id == question_id)
    total = int(session.query(AssessmentAttempt).where(*scope).count())
    rows = (
        session.query(AssessmentAttempt)
        .where(*scope)
        .order_by(AssessmentAttempt.created_at.desc(), AssessmentAttempt.id.desc())
        .offset(page.offset)
        .limit(page.limit)
        .all()
    )
    return Page.create(
        [AttemptSummaryResponse.model_validate(row) for row in rows],
        total,
        page.limit,
        page.offset,
    )


@router.get("/assessments/{attempt_id}", response_model=AttemptResponse)
def get_attempt(
    attempt_id: str,
    actor: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    attempt = session.get(AssessmentAttempt, attempt_id)
    if attempt is None or attempt.learner_id != actor.id:
        raise NotFoundError("Attempt not found")
    return _attempt_response(session, attempt)


@router.post("/assessments/{attempt_id}/submit", response_model=AttemptResponse)
def submit_attempt(
    attempt_id: str,
    payload: AttemptSubmitRequest,
    actor: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    attempt = session.get(AssessmentAttempt, attempt_id)
    if attempt is None or attempt.learner_id != actor.id:
        raise NotFoundError("Attempt not found")
    grading_service.submit_attempt(
        session, attempt=attempt, response_text=payload.response_text
    )
    progress_service.record_progress(session, attempt)
    record_audit(
        session,
        action="learning.attempt.submit",
        actor_id=actor.id,
        org_id=attempt.org_id,
        resource_type="assessment_attempt",
        resource_id=attempt.id,
        details={"score": attempt.score, "max_score": attempt.max_score},
    )
    session.commit()
    return _attempt_response(session, attempt)


def _attempt_response(session: Session, attempt: AssessmentAttempt) -> AttemptResponse:
    results = list(
        session.query(CriterionResult)
        .where(CriterionResult.attempt_id == attempt.id)
        .order_by(CriterionResult.criterion_id.asc())
        .all()
    )
    return AttemptResponse(
        id=attempt.id,
        question_id=attempt.question_id,
        status=attempt.status,
        score=attempt.score,
        max_score=attempt.max_score,
        rubric_version=attempt.rubric_version,
        evaluator_version=attempt.evaluator_version,
        submitted_at=attempt.submitted_at,
        criterion_results=[
            CriterionResultResponse.model_validate(result) for result in results
        ],
    )


# ---------------------------------------------------------------------------
# LearnTrace
# ---------------------------------------------------------------------------
@router.get("/learners/me/mastery", response_model=list[MasteryResponse])
def my_mastery(
    org_id: str | None = None,
    actor: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    return mastery_service.list_mastery(
        session, learner_id=actor.id, org_id=org_id
    )


@router.post("/learners/me/diagnoses", response_model=DiagnosisResponse)
def create_diagnosis(
    payload: DiagnosisCreateRequest,
    actor: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    diagnosis = diagnosis_service.diagnose(
        session,
        learner_id=actor.id,
        concept_id=payload.concept_id,
        org_id=payload.org_id,
    )
    record_audit(
        session,
        action="learning.diagnosis.create",
        actor_id=actor.id,
        org_id=payload.org_id,
        resource_type="diagnosis",
        resource_id=diagnosis.id,
        details={"status": diagnosis.status},
    )
    session.commit()
    return diagnosis


# ---------------------------------------------------------------------------
# Retention
# ---------------------------------------------------------------------------
@router.get("/learners/me/reviews/due", response_model=list[ReviewResponse])
def due_reviews(
    org_id: str | None = None,
    actor: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    schedules = retention_service.due_reviews(
        session, learner_id=actor.id, org_id=org_id, limit=50
    )
    return [
        ReviewResponse(
            schedule_id=schedule.id,
            status=schedule.status,
            due_at=schedule.due_at,
            interval_days=schedule.interval_days,
            repetitions=schedule.repetitions,
            lapses=schedule.lapses,
        )
        for schedule in schedules
    ]


@router.post("/learners/me/reviews/{schedule_id}", response_model=ReviewResponse)
def submit_review(
    schedule_id: str,
    payload: ReviewSubmitRequest,
    actor: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    schedule = session.get(retention_service.RetentionSchedule, schedule_id)
    if schedule is None or schedule.learner_id != actor.id:
        raise NotFoundError("Review schedule not found")
    updated = retention_service.record_review(
        session,
        schedule=schedule,
        recalled=payload.recalled,
        quality=payload.quality,
        duration_ms=payload.duration_ms,
    )
    record_audit(
        session,
        action="retention.review.submit",
        actor_id=actor.id,
        org_id=updated.org_id,
        resource_type="retention_schedule",
        resource_id=updated.id,
        details={"recalled": payload.recalled, "quality": payload.quality},
    )
    session.commit()
    return ReviewResponse(
        schedule_id=updated.id,
        status=updated.status,
        due_at=updated.due_at,
        interval_days=updated.interval_days,
        repetitions=updated.repetitions,
        lapses=updated.lapses,
    )
