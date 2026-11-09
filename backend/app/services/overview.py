"""Aggregate overview data for the caller.

Every metric is computed from rows the caller may read:

  * documents are owner-scoped (and tenant-scoped when ``org_id`` is given);
  * topics and questions follow the canonical visible-topic rule;
  * assessments, retention and mastery are learner-scoped.

Mastery is a provisional BKT estimate. It is returned with its model version
and evidence count and is never presented as a validated competence measure.
Activity is a bounded list of persisted events, not a synthetic time series.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from ..errors import AuthorizationError
from ..models.documents import DocumentProcessingState
from ..models.knowledge import Concept, SourceDocument, Topic
from ..models.learning import (
    AssessmentAttempt,
    MasteryEstimate,
    Question,
)
from ..models.retention import RetentionSchedule, ReviewAttempt
from ..security.dependencies import get_membership
from .knowledge import graph_service

PROVISIONAL_NOTE = (
    "Mastery values are provisional Bayesian Knowledge Tracing estimates "
    "(bkt-provisional-v1) and are not calibrated or validated as a measure of "
    "competence. Treat them as study signals, not grades."
)

ACTIVE_DOCUMENT_STATES = (
    DocumentProcessingState.queued.value,
    DocumentProcessingState.preprocessing.value,
    DocumentProcessingState.ocr_processing.value,
)

STRONG_TOPIC_THRESHOLD = 0.85
ATTENTION_TOPIC_THRESHOLD = 0.6


def _count(session: Session, query) -> int:
    return int(session.execute(query).scalar_one())


def _truncate(value: str, length: int = 120) -> str:
    text = " ".join(value.split())
    return text if len(text) <= length else f"{text[: length - 1]}…"


def _document_scope(learner_id: str, org_id: Optional[str]):
    return [
        SourceDocument.owner_user_id == learner_id,
        SourceDocument.org_id == org_id,
        func.coalesce(SourceDocument.processing_state, "")
        != DocumentProcessingState.deleted.value,
    ]


def build_overview(
    session: Session, *, learner_id: str, org_id: Optional[str]
) -> dict:
    if org_id is not None and get_membership(session, learner_id, org_id) is None:
        raise AuthorizationError("You are not a member of this organization")

    # --- Documents (owner + tenant scoped) --------------------------------
    document_scope = _document_scope(learner_id, org_id)
    documents_total = _count(
        session,
        select(func.count()).select_from(SourceDocument).where(*document_scope),
    )
    documents_processed = _count(
        session,
        select(func.count())
        .select_from(SourceDocument)
        .where(
            *document_scope,
            SourceDocument.processing_state == DocumentProcessingState.completed.value,
        ),
    )
    documents_processing = _count(
        session,
        select(func.count())
        .select_from(SourceDocument)
        .where(
            *document_scope,
            SourceDocument.processing_state.in_(ACTIVE_DOCUMENT_STATES),
        ),
    )
    documents_needing_review = _count(
        session,
        select(func.count())
        .select_from(SourceDocument)
        .where(
            *document_scope,
            SourceDocument.processing_state == DocumentProcessingState.review_required.value,
        ),
    )

    # --- Topics / questions (canonical visible-topic scope) ---------------
    topic_scope: list[ColumnElement[bool]] = [
        Topic.id.in_(graph_service.visible_topic_ids(learner_id))
    ]
    if org_id is not None:
        topic_scope.append(Topic.org_id == org_id)
    topic_ids = list(
        session.execute(select(Topic.id).where(*topic_scope)).scalars().all()
    )
    topics_total = len(topic_ids)

    questions_total = 0
    if topic_ids:
        questions_total = _count(
            session,
            select(func.count())
            .select_from(Question)
            .where(Question.topic_id.in_(topic_ids)),
        )

    # --- Assessments (learner scoped) -------------------------------------
    attempt_scope = [
        AssessmentAttempt.learner_id == learner_id,
        AssessmentAttempt.status == "graded",
    ]
    if org_id is not None:
        attempt_scope.append(AssessmentAttempt.org_id == org_id)
    assessments_completed = _count(
        session,
        select(func.count()).select_from(AssessmentAttempt).where(*attempt_scope),
    )

    # --- Retention due (learner scoped, visible concepts only) ------------
    retention_due = 0
    if topic_ids:
        retention_scope = [
            RetentionSchedule.learner_id == learner_id,
            RetentionSchedule.due_at <= datetime.now(timezone.utc),
            Concept.topic_id.in_(topic_ids),
        ]
        if org_id is not None:
            retention_scope.append(RetentionSchedule.org_id == org_id)
        retention_due = _count(
            session,
            select(func.count())
            .select_from(RetentionSchedule)
            .join(Concept, Concept.id == RetentionSchedule.concept_id)
            .where(*retention_scope),
        )

    # --- Mastery (learner scoped, visible concepts only) ------------------
    mastery_rows = []
    if topic_ids:
        mastery_scope = [
            MasteryEstimate.learner_id == learner_id,
            Concept.topic_id.in_(topic_ids),
        ]
        if org_id is not None:
            mastery_scope.append(MasteryEstimate.org_id == org_id)
        mastery_rows = list(
            session.execute(
                select(MasteryEstimate, Concept, Topic)
                .join(Concept, Concept.id == MasteryEstimate.concept_id)
                .join(Topic, Topic.id == Concept.topic_id)
                .where(*mastery_scope)
            ).all()
        )

    distribution_counts: dict[str, int] = {}
    topic_aggregates: dict[str, dict] = {}
    assessed_concepts = 0
    total_evidence = 0
    for estimate, _concept, topic in mastery_rows:
        distribution_counts[estimate.state] = (
            distribution_counts.get(estimate.state, 0) + 1
        )
        if estimate.evidence_count <= 0:
            continue
        assessed_concepts += 1
        total_evidence += estimate.evidence_count
        aggregate = topic_aggregates.get(topic.id)
        if aggregate is None:
            aggregate = {
                "topic_id": topic.id,
                "topic_name": topic.name,
                "values": [],
            }
            topic_aggregates[topic.id] = aggregate
        aggregate["values"].append(estimate.mastery_probability)

    topic_summaries = []
    for aggregate in topic_aggregates.values():
        values = aggregate["values"]
        topic_summaries.append(
            {
                "topic_id": aggregate["topic_id"],
                "topic_name": aggregate["topic_name"],
                "assessed_concepts": len(values),
                "mean_mastery_probability": round(sum(values) / len(values), 4),
                "min_mastery_probability": round(min(values), 4),
                "max_mastery_probability": round(max(values), 4),
            }
        )

    strong_topics = sorted(
        [
            item
            for item in topic_summaries
            if item["mean_mastery_probability"] >= STRONG_TOPIC_THRESHOLD
        ],
        key=lambda item: (-item["mean_mastery_probability"], item["topic_name"].lower()),
    )[:5]
    attention_topics = sorted(
        [
            item
            for item in topic_summaries
            if item["mean_mastery_probability"] < ATTENTION_TOPIC_THRESHOLD
        ],
        key=lambda item: (item["mean_mastery_probability"], item["topic_name"].lower()),
    )[:5]

    model_versions = {estimate.model_version for estimate, _, _ in mastery_rows}
    if not model_versions:
        model_version: Optional[str] = None
    elif len(model_versions) == 1:
        model_version = next(iter(model_versions))
    else:
        model_version = "mixed"

    # --- Recent activity (persisted events only) --------------------------
    activity: list[dict] = []

    if topic_ids:
        attempt_query = (
            select(AssessmentAttempt, Question)
            .join(Question, Question.id == AssessmentAttempt.question_id)
            .where(*attempt_scope, Question.topic_id.in_(topic_ids))
            .order_by(AssessmentAttempt.created_at.desc())
            .limit(5)
        )
        for attempt, question in session.execute(attempt_query).all():
            occurred = attempt.submitted_at or attempt.created_at
            activity.append(
                {
                    "kind": "assessment",
                    "id": attempt.id,
                    "title": _truncate(question.prompt),
                    "detail": (
                        f"Graded {attempt.score:g}/{attempt.max_score:g} "
                        f"· {attempt.evaluator_version}"
                    ),
                    "occurred_at": occurred,
                    "href": f"/questions/{question.id}",
                }
            )

        review_query = (
            select(ReviewAttempt, Concept)
            .join(Concept, Concept.id == ReviewAttempt.concept_id)
            .where(
                ReviewAttempt.learner_id == learner_id,
                Concept.topic_id.in_(topic_ids),
            )
            .order_by(ReviewAttempt.created_at.desc())
            .limit(5)
        )
        if org_id is not None:
            review_query = review_query.where(ReviewAttempt.org_id == org_id)
        for review, concept in session.execute(review_query).all():
            activity.append(
                {
                    "kind": "review",
                    "id": review.id,
                    "title": f"Retention review · {concept.canonical_name}",
                    "detail": (
                        f"{'Recalled' if review.recalled else 'Not recalled'} "
                        f"· quality {review.quality}/5"
                    ),
                    "occurred_at": review.created_at,
                    "href": "/retention",
                }
            )

    document_query = (
        select(SourceDocument)
        .where(*document_scope)
        .order_by(SourceDocument.created_at.desc())
        .limit(5)
    )
    for document in session.execute(document_query).scalars().all():
        activity.append(
            {
                "kind": "document",
                "id": document.id,
                "title": document.original_filename or document.title or "Untitled document",
                "detail": (
                    f"Processing state: {document.processing_state}"
                    if document.processing_state
                    else "Stored document"
                ),
                "occurred_at": document.created_at,
                "href": f"/documents/{document.id}",
            }
        )

    activity.sort(key=lambda item: item["occurred_at"], reverse=True)

    return {
        "metrics": {
            "documents_total": documents_total,
            "documents_processed": documents_processed,
            "documents_processing": documents_processing,
            "documents_needing_review": documents_needing_review,
            "topics_total": topics_total,
            "questions_total": questions_total,
            "assessments_completed": assessments_completed,
            "retention_due": retention_due,
            "topics_needing_attention": len(attention_topics),
        },
        "mastery": {
            "model_version": model_version,
            "assessed_concepts": assessed_concepts,
            "total_evidence": total_evidence,
            "distribution": [
                {"state": state, "count": count}
                for state, count in sorted(distribution_counts.items())
            ],
            "strong_topics": strong_topics,
            "attention_topics": attention_topics,
            "provisional": True,
            "note": PROVISIONAL_NOTE,
        },
        "recent_activity": activity[:10],
        "generated_at": datetime.now(timezone.utc),
    }
