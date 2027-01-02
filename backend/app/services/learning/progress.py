"""Assessment authoring authorization and post-grading progress hooks."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from ...errors import AuthorizationError
from ...models.knowledge import LearningObjective, Topic
from ...models.learning import AssessmentAttempt, Question
from ...security.dependencies import get_membership
from ...security.rbac import role_at_least
from ..learning import mastery as mastery_service
from ..retention import scheduling as retention_service


def is_topic_author(session: Session, *, topic: Topic, user) -> bool:
    """Whether ``user`` may author/review assessments for ``topic``.

    This is the write-side counterpart of the read-side topic visibility rule:

      * a personal topic is authored by its creator;
      * an organization topic is authored by faculty/admin/owner members.

    It deliberately does not require an organization context for a personal
    topic, so an individual author can create and edit their own questions
    without first creating an organization.
    """
    if getattr(user, "is_superuser", False):
        return True
    if topic.org_id is None:
        return topic.created_by == user.id
    membership = get_membership(session, user.id, topic.org_id)
    return membership is not None and role_at_least(membership.role, "faculty")


def authorize_topic_author(session: Session, *, topic: Topic, user) -> None:
    """Raise 403 unless ``user`` may change ``topic`` or author its assessments."""
    if not is_topic_author(session, topic=topic, user=user):
        raise AuthorizationError(
            "Changing this topic or its assessments requires the 'faculty' role "
            "or higher in the topic's organization"
        )


def authorize_org_context(
    session: Session, *, topic: Topic, org_id: Optional[str], user
) -> None:
    """Check the organization a caller wants a record filed under.

    ``org_id`` comes from the request and ends up on attempts, diagnoses and
    audit events, so it must be the topic's organization or, for a personal
    topic, one the caller belongs to.
    """
    if org_id is None:
        return
    if topic.org_id is not None:
        if org_id != topic.org_id:
            raise AuthorizationError("This topic belongs to a different organization")
        return
    if get_membership(session, user.id, org_id) is None:
        raise AuthorizationError("You are not a member of this organization")


def authorize_author(
    session: Session,
    *,
    user,
    org_id: Optional[str],
    minimum_role: str = "faculty",
) -> None:
    """Only faculty/admin/owner (or superusers) may author assessments and rubrics."""
    if getattr(user, "is_superuser", False):
        return
    if org_id is None:
        raise AuthorizationError("An organization context is required to author assessments")
    membership = get_membership(session, user.id, org_id)
    if membership is None:
        raise AuthorizationError("You are not a member of this organization")
    if not role_at_least(membership.role, minimum_role):
        raise AuthorizationError(
            f"Authoring assessments requires the '{minimum_role}' role or higher"
        )


def record_progress(session: Session, attempt: AssessmentAttempt) -> None:
    """Update mastery and retention after an attempt is graded.

    A passing attempt (score >= 60% of max) counts as a correct observation;
    otherwise it counts as incorrect. Retention is scheduled separately from
    mastery so that forgetting is not confused with never having learned.

    Criteria awaiting human review score zero until someone decides, which is
    not evidence of a wrong answer. Such an attempt is skipped here and recorded
    by the review that resolves its last criterion.
    """
    if attempt.review_state == "pending":
        return
    question = session.get(Question, attempt.question_id)
    if question is None or not question.objective_id:
        return
    objective = session.get(LearningObjective, question.objective_id)
    if objective is None or objective.concept_id is None:
        return

    max_score = attempt.max_score or 0.0
    correct = bool(max_score) and attempt.score >= 0.6 * max_score

    mastery_service.update_mastery(
        session,
        learner_id=attempt.learner_id,
        concept_id=objective.concept_id,
        org_id=attempt.org_id,
        correct=correct,
        difficulty=1.0,
    )
    schedule = retention_service.get_or_create_schedule(
        session,
        learner_id=attempt.learner_id,
        concept_id=objective.concept_id,
        org_id=attempt.org_id,
    )
    if correct and schedule.status == "never_assessed":
        from ...models.retention import RetentionStatus

        schedule.status = RetentionStatus.demonstrated.value
        schedule.due_at = datetime.now(timezone.utc) + timedelta(days=1)
        session.flush()
