"""LearnTrace prerequisite-gap diagnosis.

The diagnosis generates *competing hypotheses* for why a learner may be
struggling with a target concept, selects a diagnostic question using an
information-gain heuristic, and stores the reasoning. It never treats an
incorrect answer as proof of missing knowledge, and it returns
``insufficient_evidence`` when it cannot draw a supported conclusion.

Model-generated hypotheses are kept separate from verified graph relationships.
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...errors import NotFoundError
from ...models.knowledge import Concept, GraphVersion, LearningObjective
from ...models.learning import (
    AssessmentAttempt,
    Diagnosis,
    MasteryEstimate,
    MasteryState,
    Question,
    Rubric,
)
from . import mastery as mastery_service


def _latest_graph_version(session: Session, topic_id: str) -> Optional[GraphVersion]:
    return session.execute(
        select(GraphVersion)
        .where(GraphVersion.topic_id == topic_id)
        .order_by(GraphVersion.version.desc())
        .limit(1)
    ).scalar_one_or_none()


def prerequisite_keys(session: Session, concept: Concept) -> list[str]:
    """Return prerequisite concept keys for a concept from the latest graph."""
    graph = _latest_graph_version(session, concept.topic_id)
    if graph is None:
        return []
    target_key = concept.stable_key
    keys: list[str] = []
    for relationship in graph.snapshot.get("relationships", []):
        if (
            relationship.get("relationship_type") == "prerequisite_of"
            and relationship.get("to_key") == target_key
        ):
            keys.append(relationship["from_key"])
    return keys


def _expected_information_gain(mastery_probability: float) -> float:
    """Bernoulli variance peaks at p=0.5; use it as an uncertainty proxy."""
    p = max(0.01, min(0.99, mastery_probability))
    return round(p * (1 - p), 4)


def build_hypotheses(
    session: Session, *, learner_id: str, concept: Concept, org_id: Optional[str]
) -> list[dict]:
    keys = prerequisite_keys(session, concept)
    hypotheses: list[dict] = []
    for key in keys:
        prerequisite = session.execute(
            select(Concept).where(
                Concept.topic_id == concept.topic_id, Concept.stable_key == key
            )
        ).scalar_one_or_none()
        if prerequisite is None:
            continue
        # Only read: creating an estimate here would list a concept the learner
        # was never asked about among their results.
        estimate = session.execute(
            select(MasteryEstimate).where(
                MasteryEstimate.learner_id == learner_id,
                MasteryEstimate.concept_id == prerequisite.id,
                MasteryEstimate.org_id == org_id,
            )
        ).scalar_one_or_none()
        probability = (
            estimate.mastery_probability if estimate else mastery_service.P_INIT
        )
        evidence_count = estimate.evidence_count if estimate else 0
        hypotheses.append(
            {
                "concept_id": prerequisite.id,
                "stable_key": prerequisite.stable_key,
                "canonical_name": prerequisite.canonical_name,
                "mastery_probability": probability,
                "evidence_count": evidence_count,
                "likely_gap": mastery_service.classify(probability, evidence_count)
                == MasteryState.failing.value,
                "information_gain": _expected_information_gain(probability),
            }
        )
    return hypotheses


def _too_little_evidence(hypothesis: dict) -> bool:
    state = mastery_service.classify(
        hypothesis["mastery_probability"], hypothesis["evidence_count"]
    )
    return state in {
        MasteryState.never_assessed.value,
        MasteryState.insufficient_evidence.value,
    }


def select_diagnostic_question(
    session: Session, *, learner_id: str, hypotheses: list[dict]
) -> Optional[tuple[dict, Question]]:
    """Choose the open hypothesis worth testing next that has a question.

    Prerequisites the learner has already shown they know are not tested again.
    """
    open_hypotheses = [
        h for h in hypotheses if h["likely_gap"] or _too_little_evidence(h)
    ]
    for hypothesis in sorted(
        open_hypotheses, key=lambda h: h["information_gain"], reverse=True
    ):
        question = available_diagnostic_question(
            session, learner_id=learner_id, concept_id=hypothesis["concept_id"]
        )
        if question is not None:
            return hypothesis, question
    return None


def available_diagnostic_question(
    session: Session, *, learner_id: str, concept_id: str
) -> Optional[Question]:
    """Return an unattempted, gradable question about this concept, if any.

    A question is about a concept only through its objective. Another question
    from the same topic would say nothing about the prerequisite in doubt.
    """
    attempted = select(AssessmentAttempt.question_id).where(
        AssessmentAttempt.learner_id == learner_id
    )
    return session.execute(
        select(Question)
        .join(LearningObjective, LearningObjective.id == Question.objective_id)
        .where(LearningObjective.concept_id == concept_id)
        .where(Question.id.not_in(attempted))
        .where(Question.id.in_(select(Rubric.question_id)))
        .order_by(Question.created_at.asc(), Question.id)
        .limit(1)
    ).scalar_one_or_none()


def _conclude(hypotheses: list[dict]) -> str:
    """Say what the recorded evidence supports, and nothing more."""
    gaps = [h for h in hypotheses if h["likely_gap"]]
    if gaps:
        weakest = min(gaps, key=lambda h: h["mastery_probability"])
        return (
            f"Most likely gap: {weakest['canonical_name']} "
            f"(mastery {weakest['mastery_probability']:.2f}, "
            f"evidence {weakest['evidence_count']})."
        )
    unknown = [h["canonical_name"] for h in hypotheses if _too_little_evidence(h)]
    if unknown:
        return (
            "No gap can be named yet: there is too little evidence about "
            + ", ".join(unknown)
            + "."
        )
    return "No likely gap: the evidence on every prerequisite is good."


def diagnose(
    session: Session,
    *,
    learner_id: str,
    concept_id: str,
    org_id: Optional[str],
) -> Diagnosis:
    concept = session.get(Concept, concept_id)
    if concept is None:
        raise NotFoundError("Concept not found")

    hypotheses = build_hypotheses(
        session, learner_id=learner_id, concept=concept, org_id=org_id
    )

    if not hypotheses:
        diagnosis = Diagnosis(
            learner_id=learner_id,
            concept_id=concept_id,
            org_id=org_id,
            hypotheses=hypotheses,
            status="insufficient_evidence",
            conclusion=(
                "No supported prerequisite relationships were found for this concept, "
                "so no gap diagnosis can be made."
            ),
            evidence_summary="No prerequisite relationships in the published graph.",
        )
        session.add(diagnosis)
        session.flush()
        return diagnosis

    selected = select_diagnostic_question(
        session, learner_id=learner_id, hypotheses=hypotheses
    )
    conclusion = _conclude(hypotheses)
    if selected is not None:
        status = "awaiting_response"
        evidence_summary = (
            f"The next question tests {selected[0]['canonical_name']}, chosen by "
            "expected information gain among the prerequisites still in doubt."
        )
    else:
        undecided = any(_too_little_evidence(h) for h in hypotheses) and not any(
            h["likely_gap"] for h in hypotheses
        )
        status = "insufficient_evidence" if undecided else "completed"
        evidence_summary = "Prerequisites considered: " + ", ".join(
            h["canonical_name"] for h in hypotheses
        )
        if undecided:
            conclusion += " There is no unanswered question about them to ask next."

    diagnosis = Diagnosis(
        learner_id=learner_id,
        concept_id=concept_id,
        org_id=org_id,
        hypotheses=hypotheses,
        selected_question_id=selected[1].id if selected else None,
        status=status,
        conclusion=conclusion,
        evidence_summary=evidence_summary,
    )
    session.add(diagnosis)
    session.flush()
    return diagnosis
