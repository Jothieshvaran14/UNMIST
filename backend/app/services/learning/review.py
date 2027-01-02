"""Human grading-review queue, detail and resolution.

Only criteria the deterministic grader flagged for review enter the queue.
Machine results are immutable: a resolution records the human decision in
separate columns plus an append-only ``criterion_reviews`` row, then recomputes
the attempt's final score from effective criterion points.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ...errors import ConflictError, NotFoundError, ValidationError
from ...models.knowledge import Source, SourceDocument, SourcePassage, Topic
from ...models.learning import (
    AssessmentAttempt,
    CriterionResult,
    CriterionReview,
    Question,
    Rubric,
)
from ...models.user import User
from ...schemas.learning import (
    MachineResultResponse,
    ReviewCriterionResponse,
    ReviewDetailResponse,
    ReviewEvidenceResponse,
    ReviewHistoryEntry,
    ReviewQueueItemResponse,
    ReviewResolveRequest,
)
from ...services.audit import record_audit
from . import progress as progress_service
from .authoring import authorable_topic_scope

PENDING = "review"
ACCEPTED = "accepted"
CORRECTED = "corrected"
RESOLVED = (ACCEPTED, CORRECTED)
QUEUE_STATUSES = (PENDING, *RESOLVED)


def _reviewer_scope(user):
    scope = authorable_topic_scope(user)
    if scope is None:
        return None
    return Question.topic_id.in_(select(Topic.id).where(scope))


def _load_attempt_context(
    session: Session, *, result: CriterionResult, user
) -> tuple[AssessmentAttempt, Question, Topic]:
    attempt = session.get(AssessmentAttempt, result.attempt_id)
    if attempt is None:
        raise NotFoundError("Assessment attempt not found")
    question = session.get(Question, attempt.question_id)
    if question is None:
        raise NotFoundError("Question not found")
    topic = session.get(Topic, question.topic_id)
    if topic is None:
        raise NotFoundError("Topic not found")
    progress_service.authorize_topic_author(session, topic=topic, user=user)
    return attempt, question, topic


def _load_authorized_result(
    session: Session, *, result_id: str, user, for_update: bool = False
) -> tuple[CriterionResult, AssessmentAttempt, Question, Topic]:
    query = select(CriterionResult).where(CriterionResult.id == result_id)
    if for_update:
        query = query.with_for_update()
    result = session.execute(query).scalar_one_or_none()
    if result is None:
        raise NotFoundError("Review item not found")
    attempt, question, topic = _load_attempt_context(
        session, result=result, user=user
    )
    return result, attempt, question, topic


def _rubric_map(
    session: Session, rows: list[tuple[CriterionResult, AssessmentAttempt]]
) -> dict[tuple[str, Optional[int]], Rubric]:
    """Load rubric versions referenced by the queue rows in one query."""
    question_ids = {attempt.question_id for _result, attempt in rows}
    if not question_ids:
        return {}
    rubrics = session.execute(
        select(Rubric).where(Rubric.question_id.in_(question_ids))
    ).scalars().all()
    by_key: dict[tuple[str, Optional[int]], Rubric] = {
        (rubric.question_id, rubric.version): rubric for rubric in rubrics
    }
    latest: dict[str, Rubric] = {}
    for rubric in rubrics:
        current = latest.get(rubric.question_id)
        if current is None or rubric.version > current.version:
            latest[rubric.question_id] = rubric
    for question_id, rubric in latest.items():
        by_key.setdefault((question_id, None), rubric)
    return by_key


def _criterion(
    result: CriterionResult,
    attempt: AssessmentAttempt,
    rubrics: dict[tuple[str, Optional[int]], Rubric],
) -> ReviewCriterionResponse:
    rubric = rubrics.get((attempt.question_id, attempt.rubric_version)) or rubrics.get(
        (attempt.question_id, None)
    )
    criterion = None
    if rubric is not None:
        criterion = next(
            (
                item
                for item in (rubric.criteria or [])
                if str(item.get("id")) == result.criterion_id
            ),
            None,
        )
    if criterion is None:
        return ReviewCriterionResponse(
            id=result.criterion_id,
            description=result.criterion_description or result.criterion_id,
            max_points=result.max_points,
            check={},
            partial_credit=False,
            acceptable_alternatives=[],
        )
    return ReviewCriterionResponse(
        id=str(criterion.get("id", result.criterion_id)),
        description=str(criterion.get("description", result.criterion_description or "")),
        max_points=float(criterion.get("max_points", result.max_points)),
        check=dict(criterion.get("check") or {}),
        partial_credit=bool(criterion.get("partial_credit", False)),
        acceptable_alternatives=list(criterion.get("acceptable_alternatives") or []),
    )


def _priority(result: CriterionResult, attempt: AssessmentAttempt) -> str:
    if result.confidence < 0.7:
        return "low_confidence"
    submitted = attempt.submitted_at
    if submitted is not None:
        submitted = (
            submitted.replace(tzinfo=timezone.utc) if submitted.tzinfo is None else submitted
        )
        if datetime.now(timezone.utc) - submitted > timedelta(days=3):
            return "overdue"
    return "standard"


def _queue_item(
    result: CriterionResult,
    attempt: AssessmentAttempt,
    question: Question,
    learner: User,
    rubrics: dict[tuple[str, Optional[int]], Rubric],
) -> ReviewQueueItemResponse:
    criterion = _criterion(result, attempt, rubrics)
    return ReviewQueueItemResponse(
        id=result.id,
        attempt_id=attempt.id,
        question_id=question.id,
        question_prompt=question.prompt,
        topic_id=question.topic_id,
        org_id=attempt.org_id,
        learner_id=attempt.learner_id,
        learner_display_name=learner.display_name if learner is not None else None,
        criterion_id=result.criterion_id,
        criterion_description=criterion.description,
        criterion_max_points=criterion.max_points,
        machine_points=result.points,
        machine_explanation=result.explanation,
        confidence=result.confidence,
        review_status=result.review_status,
        submitted_at=attempt.submitted_at,
        created_at=result.created_at,
        review_revision=result.review_revision,
        priority=_priority(result, attempt),
    )


def list_reviews(
    session: Session,
    *,
    user,
    status: str,
    question_id: Optional[str],
    search: Optional[str],
    limit: int,
    offset: int,
) -> tuple[list[ReviewQueueItemResponse], int]:
    clauses = []
    if status == "pending":
        clauses.append(CriterionResult.review_status == PENDING)
    elif status == "resolved":
        clauses.append(CriterionResult.review_status.in_(RESOLVED))
    else:
        clauses.append(CriterionResult.review_status.in_(QUEUE_STATUSES))

    scope = _reviewer_scope(user)
    if scope is not None:
        clauses.append(scope)
    if question_id is not None:
        clauses.append(Question.id == question_id)
    if search:
        needle = f"%{search.strip()}%"
        clauses.append(
            or_(
                Question.prompt.ilike(needle),
                CriterionResult.criterion_id.ilike(needle),
                CriterionResult.criterion_description.ilike(needle),
                User.display_name.ilike(needle),
            )
        )

    joins = (
        select(CriterionResult, AssessmentAttempt, Question, User)
        .join(AssessmentAttempt, AssessmentAttempt.id == CriterionResult.attempt_id)
        .join(Question, Question.id == AssessmentAttempt.question_id)
        .join(User, User.id == AssessmentAttempt.learner_id)
        .where(*clauses)
    )
    count_query = (
        select(func.count())
        .select_from(CriterionResult)
        .join(AssessmentAttempt, AssessmentAttempt.id == CriterionResult.attempt_id)
        .join(Question, Question.id == AssessmentAttempt.question_id)
        .join(User, User.id == AssessmentAttempt.learner_id)
        .where(*clauses)
    )
    total = int(session.execute(count_query).scalar_one())
    rows = session.execute(
        joins.order_by(
            AssessmentAttempt.submitted_at.asc(),
            CriterionResult.created_at.asc(),
            CriterionResult.id.asc(),
        )
        .limit(limit)
        .offset(offset)
    ).all()

    rubric_lookup = _rubric_map(
        session, [(result, attempt) for result, attempt, _question, _user in rows]
    )
    items = [
        _queue_item(result, attempt, question, learner, rubric_lookup)
        for result, attempt, question, learner in rows
    ]
    return items, total


def _history(session: Session, result_id: str) -> list[ReviewHistoryEntry]:
    rows = session.execute(
        select(CriterionReview, User)
        .outerjoin(User, User.id == CriterionReview.reviewer_id)
        .where(CriterionReview.criterion_result_id == result_id)
        .order_by(CriterionReview.created_at.asc())
    ).all()
    return [
        ReviewHistoryEntry(
            reviewer_id=review.reviewer_id,
            reviewer_display_name=reviewer.display_name if reviewer else None,
            decision=review.decision,
            previous_points=review.previous_points,
            points=review.points,
            feedback=review.feedback,
            reason=review.reason,
            created_at=review.created_at,
        )
        for review, reviewer in rows
    ]


def _evidence(session: Session, topic_id: str) -> list[ReviewEvidenceResponse]:
    rows = session.execute(
        select(SourcePassage, SourceDocument, Source)
        .join(SourceDocument, SourceDocument.id == SourcePassage.document_id)
        .join(Source, Source.id == SourceDocument.source_id)
        .where(SourceDocument.topic_id == topic_id)
        .order_by(SourcePassage.locator.asc(), SourcePassage.id.asc())
        .limit(5)
    ).all()
    return [
        ReviewEvidenceResponse(
            passage_id=passage.id,
            document_id=document.id,
            document_title=document.title,
            locator=passage.locator,
            text=passage.text,
            publisher=source.publisher,
            license_status=source.license_status,
        )
        for passage, document, source in rows
    ]


def _detail(
    session: Session,
    *,
    result: CriterionResult,
    attempt: AssessmentAttempt,
    question: Question,
    learner: Optional[User],
) -> ReviewDetailResponse:
    rubric_lookup = _rubric_map(session, [(result, attempt)])
    criterion = _criterion(result, attempt, rubric_lookup)
    return ReviewDetailResponse(
        id=result.id,
        attempt_id=attempt.id,
        question_id=question.id,
        question_prompt=question.prompt,
        topic_id=question.topic_id,
        org_id=attempt.org_id,
        learner_id=attempt.learner_id,
        learner_display_name=learner.display_name if learner else None,
        response_text=attempt.response_text,
        criterion=criterion,
        machine=MachineResultResponse(
            points=result.points,
            max_points=result.max_points,
            evidence_spans=list(result.evidence_spans or []),
            explanation=result.explanation,
            confidence=result.confidence,
            review_status=result.review_status,
        ),
        review_status=result.review_status,
        review_revision=result.review_revision,
        reviewed_at=result.reviewed_at,
        review_history=_history(session, result.id),
        evidence=_evidence(session, question.topic_id),
        rubric_version=attempt.rubric_version,
        evaluator_version=attempt.evaluator_version,
        submitted_at=attempt.submitted_at,
        attempt_score=attempt.score,
        attempt_machine_score=attempt.machine_score,
        attempt_max_score=attempt.max_score,
        review_state=attempt.review_state,
    )


def get_review(
    session: Session, *, user, result_id: str
) -> ReviewDetailResponse:
    result, attempt, question, _topic = _load_authorized_result(
        session, result_id=result_id, user=user
    )
    learner = session.get(User, attempt.learner_id)
    return _detail(
        session, result=result, attempt=attempt, question=question, learner=learner
    )


def _recompute_attempt(session: Session, attempt: AssessmentAttempt) -> None:
    if attempt.machine_score is None:
        attempt.machine_score = attempt.score
    results = session.execute(
        select(CriterionResult).where(CriterionResult.attempt_id == attempt.id)
    ).scalars().all()
    attempt.score = round(
        sum(
            result.final_points
            if result.final_points is not None
            else result.points
            for result in results
        ),
        4,
    )
    statuses = {result.review_status for result in results}
    if PENDING in statuses:
        attempt.review_state = "pending"
    elif statuses & set(RESOLVED):
        attempt.review_state = "resolved"
    else:
        attempt.review_state = "none"


def resolve_review(
    session: Session,
    *,
    user,
    result_id: str,
    payload: ReviewResolveRequest,
) -> ReviewDetailResponse:
    result, attempt, question, _topic = _load_authorized_result(
        session, result_id=result_id, user=user, for_update=True
    )

    if result.review_status != PENDING:
        raise ConflictError("This criterion has already been reviewed")
    if payload.expected_revision != result.review_revision:
        raise ConflictError(
            "Another reviewer changed this item. Reload before resolving it."
        )

    if payload.decision == "accept":
        if payload.score is not None and not math.isclose(
            payload.score, result.points, rel_tol=1e-9, abs_tol=1e-9
        ):
            raise ValidationError(
                "Accepting a machine result cannot change its score"
            )
        final_points = result.points
    else:
        if payload.score is None:
            raise ValidationError("A corrected score is required")
        if payload.score < 0 or payload.score > result.max_points:
            raise ValidationError(
                f"Score must be between 0 and {result.max_points}"
            )
        final_points = round(payload.score, 4)

    now = datetime.now(timezone.utc)
    review = CriterionReview(
        criterion_result_id=result.id,
        attempt_id=attempt.id,
        reviewer_id=user.id,
        decision=payload.decision,
        previous_points=result.points,
        points=final_points,
        feedback=payload.feedback,
        reason=payload.reason,
    )
    session.add(review)

    result.final_points = final_points
    result.review_decision = payload.decision
    result.review_feedback = payload.feedback
    result.review_reason = payload.reason
    result.review_revision += 1
    result.review_status = ACCEPTED if payload.decision == "accept" else CORRECTED
    result.reviewer_id = user.id
    result.reviewed_at = now

    session.flush()
    # Two reviewers can finish an attempt's last criteria at the same time. The
    # lock makes the second one see the first one's decision. ``key_share``
    # because the review row inserted above already holds a key-share lock here.
    session.refresh(attempt, with_for_update={"key_share": True})
    _recompute_attempt(session, attempt)
    progress_service.record_progress(session, attempt)
    record_audit(
        session,
        action="learning.review.resolve",
        actor_id=user.id,
        org_id=attempt.org_id,
        resource_type="criterion_result",
        resource_id=result.id,
        details={
            "attempt_id": attempt.id,
            "criterion_id": result.criterion_id,
            "decision": payload.decision,
            "machine_points": result.points,
            "final_points": final_points,
            "revision": result.review_revision,
            "feedback_provided": bool(payload.feedback),
            "reason_provided": bool(payload.reason),
        },
    )
    session.flush()

    learner = session.get(User, attempt.learner_id)
    return _detail(
        session, result=result, attempt=attempt, question=question, learner=learner
    )
