"""Question and rubric authoring services.

The routes stay thin: authorization, optimistic concurrency, versioning and
audit live here so every authoring entry point follows the same rules.

Rubrics are immutable. Editing a rubric creates a new version row; historical
attempts keep pointing at the rubric version they were graded with, so an edit
can never rewrite the grading context of an existing result.
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from ...errors import ConflictError, NotFoundError, ValidationError
from ...models.knowledge import Concept, LearningObjective, Topic
from ...models.learning import Question, Rubric
from ...models.org import OrgMembership
from ...schemas.learning import (
    QuestionCreateRequest,
    QuestionUpdateRequest,
    RubricCreateRequest,
    RubricSummaryResponse,
    RubricUpdateRequest,
)
from ...services.audit import record_audit
from . import progress as progress_service

AUTHOR_ROLES = ("faculty", "admin", "owner")


def authorable_topic_scope(user):
    """SQL clause matching topics the user may author/review.

    ``None`` means "no restriction" (superuser). Personal topics are authorable
    only by their creator; organization topics only by faculty+ members.
    """
    if getattr(user, "is_superuser", False):
        return None
    author_org_ids = (
        select(OrgMembership.org_id)
        .where(
            OrgMembership.user_id == user.id,
            OrgMembership.role.in_(AUTHOR_ROLES),
        )
        .scalar_subquery()
    )
    return or_(
        and_(Topic.org_id.is_(None), Topic.created_by == user.id),
        Topic.org_id.in_(author_org_ids),
    )


def next_rubric_version(session: Session, question_id: str) -> int:
    current = session.execute(
        select(func.coalesce(func.max(Rubric.version), 0)).where(
            Rubric.question_id == question_id
        )
    ).scalar_one()
    return int(current) + 1


def _effective_org_id(
    session: Session, *, topic: Topic, payload_org_id: Optional[str], user
) -> Optional[str]:
    """Reject cross-tenant writes, then return the audit tenant."""
    progress_service.authorize_org_context(
        session, topic=topic, org_id=payload_org_id, user=user
    )
    return topic.org_id or payload_org_id


def _load_objective(
    session: Session, *, objective_id: str, topic_id: str
) -> LearningObjective:
    objective = session.get(LearningObjective, objective_id)
    if objective is None:
        raise NotFoundError("Learning objective not found")
    if objective.topic_id != topic_id:
        raise ValidationError("Learning objective belongs to a different topic")
    return objective


def _check_concept(session: Session, *, concept_id: str, topic_id: str) -> None:
    concept = session.get(Concept, concept_id)
    if concept is None:
        raise NotFoundError("Concept not found")
    if concept.topic_id != topic_id:
        raise ValidationError("Concept belongs to a different topic")


def question_concept(session: Session, question: Question) -> Optional[Concept]:
    """The concept a question is evidence for, through its objective."""
    if question.objective_id is None:
        return None
    return session.execute(
        select(Concept)
        .join(LearningObjective, LearningObjective.concept_id == Concept.id)
        .where(LearningObjective.id == question.objective_id)
    ).scalar_one_or_none()


def _link_concept(
    session: Session, *, actor, question: Question, concept_id: Optional[str]
) -> None:
    """Point a question at a concept, or at none.

    Objectives can be shared, so a change gives this question its own objective
    instead of editing one that other questions may use.
    """
    if concept_id is not None:
        _check_concept(session, concept_id=concept_id, topic_id=question.topic_id)
    current = question_concept(session, question)
    if (current.id if current else None) == concept_id:
        return
    objective = LearningObjective(
        topic_id=question.topic_id,
        concept_id=concept_id,
        statement=question.prompt,
        created_by=actor.id,
    )
    session.add(objective)
    session.flush()
    question.objective_id = objective.id


# ---------------------------------------------------------------------------
# Questions
# ---------------------------------------------------------------------------
def create_question(
    session: Session, *, actor, payload: QuestionCreateRequest
) -> Question:
    from ...services.knowledge import graph_service

    topic = graph_service.get_topic(session, payload.topic_id)
    progress_service.authorize_topic_author(session, topic=topic, user=actor)
    org_id = _effective_org_id(
        session, topic=topic, payload_org_id=payload.org_id, user=actor
    )

    if payload.objective_id:
        objective = _load_objective(
            session, objective_id=payload.objective_id, topic_id=topic.id
        )
    else:
        if payload.concept_id:
            _check_concept(session, concept_id=payload.concept_id, topic_id=topic.id)
        objective = LearningObjective(
            topic_id=topic.id,
            concept_id=payload.concept_id or None,
            statement=payload.prompt,
            created_by=actor.id,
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
        org_id=org_id,
        resource_type="question",
        resource_id=question.id,
    )
    return question


def update_question(
    session: Session, *, actor, question: Question, payload: QuestionUpdateRequest
) -> Question:
    from ...services.knowledge import graph_service

    current_topic = graph_service.get_topic(session, question.topic_id)
    progress_service.authorize_topic_author(
        session, topic=current_topic, user=actor
    )

    if payload.expected_version != question.version:
        raise ConflictError(
            "This question changed since you opened it. Reload and try again."
        )

    fields = payload.model_fields_set
    target_topic = current_topic
    if "topic_id" in fields and payload.topic_id and payload.topic_id != question.topic_id:
        target_topic = graph_service.get_topic(session, payload.topic_id)
        progress_service.authorize_topic_author(
            session, topic=target_topic, user=actor
        )
        question.topic_id = target_topic.id

    org_id = _effective_org_id(
        session, topic=target_topic, payload_org_id=payload.org_id, user=actor
    )

    if "objective_id" in fields:
        if payload.objective_id is None:
            question.objective_id = None
        else:
            objective = _load_objective(
                session, objective_id=payload.objective_id, topic_id=target_topic.id
            )
            question.objective_id = objective.id
    elif question.objective_id and target_topic.id != current_topic.id:
        # Moving a question must not leave an objective from the old topic
        # attached to it. Clear it rather than silently keeping invalid data.
        existing_objective = session.get(LearningObjective, question.objective_id)
        if existing_objective is None or existing_objective.topic_id != target_topic.id:
            question.objective_id = None

    if "prompt" in fields and payload.prompt is not None:
        question.prompt = payload.prompt
    if "concept_id" in fields:
        _link_concept(
            session,
            actor=actor,
            question=question,
            concept_id=payload.concept_id or None,
        )
    if "question_type" in fields and payload.question_type is not None:
        question.question_type = payload.question_type
    if "reference_answer" in fields:
        question.reference_answer = payload.reference_answer
    if "checks" in fields and payload.checks is not None:
        question.checks = payload.checks

    question.version += 1
    record_audit(
        session,
        action="learning.question.update",
        actor_id=actor.id,
        org_id=org_id,
        resource_type="question",
        resource_id=question.id,
        details={
            "version": question.version,
            "fields": sorted(fields - {"expected_version", "org_id"}),
        },
    )
    session.flush()
    return question


# ---------------------------------------------------------------------------
# Rubrics
# ---------------------------------------------------------------------------
def create_rubric(
    session: Session,
    *,
    actor,
    question: Question,
    payload: RubricCreateRequest,
) -> Rubric:
    from ...services.knowledge import graph_service

    topic = graph_service.get_topic(session, question.topic_id)
    progress_service.authorize_topic_author(session, topic=topic, user=actor)
    org_id = _effective_org_id(
        session, topic=topic, payload_org_id=payload.org_id, user=actor
    )

    version = next_rubric_version(session, question.id)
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
        org_id=org_id,
        resource_type="rubric",
        resource_id=rubric.id,
        details={"version": version},
    )
    return rubric


def update_rubric(
    session: Session,
    *,
    actor,
    question: Question,
    rubric: Rubric,
    payload: RubricUpdateRequest,
) -> Rubric:
    from ...services.knowledge import graph_service

    if rubric.question_id != question.id:
        raise NotFoundError("Rubric not found")
    topic = graph_service.get_topic(session, question.topic_id)
    progress_service.authorize_topic_author(session, topic=topic, user=actor)
    org_id = _effective_org_id(
        session, topic=topic, payload_org_id=payload.org_id, user=actor
    )

    if payload.expected_version != rubric.version:
        raise ConflictError(
            "This rubric changed since you opened it. Reload and try again."
        )
    latest = next_rubric_version(session, question.id) - 1
    if rubric.version != latest:
        raise ConflictError(
            "Only the latest rubric version can be edited. "
            "Historical versions are immutable."
        )

    version = latest + 1
    replacement = Rubric(
        question_id=question.id,
        version=version,
        criteria=[criterion.model_dump() for criterion in payload.criteria],
        created_by=actor.id,
    )
    session.add(replacement)
    session.flush()
    record_audit(
        session,
        action="learning.rubric.update",
        actor_id=actor.id,
        org_id=org_id,
        resource_type="rubric",
        resource_id=replacement.id,
        details={
            "from_version": rubric.version,
            "to_version": version,
            "previous_rubric_id": rubric.id,
        },
    )
    return replacement


def get_rubric(session: Session, *, actor, rubric_id: str) -> tuple[Rubric, Question]:
    from ...services.knowledge import graph_service

    rubric = session.get(Rubric, rubric_id)
    if rubric is None:
        raise NotFoundError("Rubric not found")
    question = session.get(Question, rubric.question_id)
    if question is None:
        raise NotFoundError("Question not found")
    topic = graph_service.get_topic(session, question.topic_id)
    progress_service.authorize_topic_author(session, topic=topic, user=actor)
    return rubric, question


def list_rubric_catalogue(
    session: Session,
    *,
    actor,
    search: Optional[str],
    question_id: Optional[str],
    limit: int,
    offset: int,
) -> tuple[list[RubricSummaryResponse], int]:
    """Current (latest-version) rubrics in topics the caller may author."""
    latest = (
        select(
            Rubric.question_id.label("question_id"),
            func.max(Rubric.version).label("version"),
        )
        .group_by(Rubric.question_id)
        .subquery()
    )

    clauses = []
    scope = authorable_topic_scope(actor)
    if scope is not None:
        clauses.append(scope)
    if question_id is not None:
        clauses.append(Rubric.question_id == question_id)
    if search:
        clauses.append(Question.prompt.ilike(f"%{search.strip()}%"))

    base = (
        select(Rubric, Question)
        .join(Question, Question.id == Rubric.question_id)
        .join(Topic, Topic.id == Question.topic_id)
        .join(
            latest,
            and_(
                latest.c.question_id == Rubric.question_id,
                latest.c.version == Rubric.version,
            ),
        )
        .where(*clauses)
    )
    count_query = (
        select(func.count())
        .select_from(Rubric)
        .join(Question, Question.id == Rubric.question_id)
        .join(Topic, Topic.id == Question.topic_id)
        .join(
            latest,
            and_(
                latest.c.question_id == Rubric.question_id,
                latest.c.version == Rubric.version,
            ),
        )
        .where(*clauses)
    )
    total = int(session.execute(count_query).scalar_one())
    rows = session.execute(
        base.order_by(Rubric.updated_at.desc(), Rubric.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()

    items: list[RubricSummaryResponse] = []
    for rubric, question in rows:
        criteria = rubric.criteria or []
        items.append(
            RubricSummaryResponse(
                id=rubric.id,
                question_id=question.id,
                question_prompt=question.prompt,
                topic_id=question.topic_id,
                version=rubric.version,
                criterion_count=len(criteria),
                total_points=round(
                    sum(float(criterion.get("max_points", 0)) for criterion in criteria),
                    4,
                ),
                checks_visible=True,
                created_at=rubric.created_at,
                updated_at=rubric.updated_at,
            )
        )
    return items, total
