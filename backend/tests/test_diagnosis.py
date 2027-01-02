"""LearnTrace prerequisite-gap diagnosis tests."""

from __future__ import annotations

from _db_helpers import make_user
from app.models.knowledge import Concept, GraphVersion, LearningObjective
from app.models.learning import AssessmentAttempt, Question, Rubric
from app.services.learning import diagnosis, mastery
from app.services.profiles.profile import build_profile


def _graph_concepts(db_session):
    """Create a user, a topic with two linked concepts, and a published graph version."""
    from app.models.knowledge import (
        Concept,
        ConceptRelationship,
        GraphBuild,
        Topic,
    )

    user = make_user(db_session, email="diagnosis@example.com")
    topic = Topic(name="Functions", slug="functions")
    db_session.add(topic)
    db_session.flush()
    prerequisite = Concept(
        topic_id=topic.id, stable_key="closures", canonical_name="Closures"
    )
    target = Concept(
        topic_id=topic.id, stable_key="decorators", canonical_name="Decorators"
    )
    db_session.add_all([prerequisite, target])
    db_session.flush()
    db_session.add(
        ConceptRelationship(
            from_concept_id=prerequisite.id,
            to_concept_id=target.id,
            relationship_type="prerequisite_of",
        )
    )
    build = GraphBuild(topic_id=topic.id, status="succeeded", trigger="manual")
    db_session.add(build)
    db_session.flush()
    snapshot = {
        "concepts": [
            {"stable_key": "closures", "canonical_name": "Closures"},
            {"stable_key": "decorators", "canonical_name": "Decorators"},
        ],
        "relationships": [
            {
                "from_key": "closures",
                "to_key": "decorators",
                "relationship_type": "prerequisite_of",
            }
        ],
    }
    db_session.add(
        GraphVersion(
            build_id=build.id,
            topic_id=topic.id,
            version=1,
            status="published",
            snapshot=snapshot,
            validation_report={},
            concept_count=2,
            relationship_count=1,
        )
    )
    db_session.flush()
    return user, topic, target, prerequisite


def test_diagnosis_without_graph_is_insufficient(db_session):
    user = make_user(db_session, email="diag-none@example.com")
    topic_name = "No Graph Topic"
    topic = __import__("app.models.knowledge", fromlist=["Topic"]).Topic(
        name=topic_name, slug="no-graph"
    )
    db_session.add(topic)
    db_session.flush()
    concept = Concept(topic_id=topic.id, stable_key="target", canonical_name="Target")
    db_session.add(concept)
    db_session.flush()

    result = diagnosis.diagnose(
        db_session, learner_id=user.id, concept_id=concept.id, org_id=None
    )
    assert result.status == "insufficient_evidence"
    assert result.hypotheses == []


def test_diagnosis_with_graph_but_no_question_is_insufficient(db_session):
    user, _topic, target, _prereq = _graph_concepts(db_session)

    result = diagnosis.diagnose(
        db_session, learner_id=user.id, concept_id=target.id, org_id=None
    )
    assert result.status == "insufficient_evidence"
    assert result.hypotheses  # prerequisite hypotheses were generated


def _question(db_session, concept, *, topic=None, gradable=True):
    """A question, linked to ``concept`` unless that is ``None``."""
    topic_id = concept.topic_id if concept else topic.id
    objective = None
    if concept is not None:
        objective = LearningObjective(
            topic_id=topic_id, concept_id=concept.id, statement="Explain it"
        )
        db_session.add(objective)
        db_session.flush()
    question = Question(
        topic_id=topic_id,
        objective_id=objective.id if objective else None,
        prompt="Explain it",
        question_type="short_answer",
    )
    db_session.add(question)
    db_session.flush()
    if gradable:
        db_session.add(Rubric(question_id=question.id, version=1, criteria=[]))
        db_session.flush()
    return question


def _add_prerequisite(db_session, topic, key):
    """A second prerequisite of the decorators concept."""
    concept = Concept(topic_id=topic.id, stable_key=key, canonical_name=key.title())
    db_session.add(concept)
    graph = db_session.query(GraphVersion).filter_by(topic_id=topic.id).one()
    edge = {
        "from_key": key,
        "to_key": "decorators",
        "relationship_type": "prerequisite_of",
    }
    graph.snapshot = {
        **graph.snapshot,
        "relationships": [*graph.snapshot["relationships"], edge],
    }
    db_session.flush()
    return concept


def _answers(db_session, user, concept, *results):
    for correct in results:
        mastery.update_mastery(
            db_session,
            learner_id=user.id,
            concept_id=concept.id,
            org_id=None,
            correct=correct,
        )


def _diagnose(db_session, user, concept):
    return diagnosis.diagnose(
        db_session, learner_id=user.id, concept_id=concept.id, org_id=None
    )


def test_the_question_tests_the_prerequisite_and_can_be_graded(db_session):
    user, topic, target, prerequisite = _graph_concepts(db_session)
    _question(db_session, target)
    _question(db_session, None, topic=topic)
    _question(db_session, prerequisite, gradable=False)
    assert _diagnose(db_session, user, target).selected_question_id is None

    question = _question(db_session, prerequisite)
    result = _diagnose(db_session, user, target)
    assert result.status == "awaiting_response"
    assert result.selected_question_id == question.id
    assert "Closures" in result.evidence_summary


def test_an_attempted_question_is_not_asked_again(db_session):
    user, _topic, target, prerequisite = _graph_concepts(db_session)
    question = _question(db_session, prerequisite)
    db_session.add(AssessmentAttempt(question_id=question.id, learner_id=user.id))
    db_session.flush()
    assert _diagnose(db_session, user, target).selected_question_id is None


def test_a_prerequisite_without_questions_does_not_hide_one_that_has_some(db_session):
    user, topic, target, prerequisite = _graph_concepts(db_session)
    scopes = _add_prerequisite(db_session, topic, "scopes")
    _answers(db_session, user, scopes, False)  # closures is the more uncertain one
    question = _question(db_session, scopes)
    assert _diagnose(db_session, user, target).selected_question_id == question.id


def test_no_gap_is_claimed_without_evidence(db_session):
    user, _topic, target, prerequisite = _graph_concepts(db_session)
    _question(db_session, prerequisite)
    for answers in [(), (False,)]:
        _answers(db_session, user, prerequisite, *answers)
        result = _diagnose(db_session, user, target)
        assert result.hypotheses[0]["likely_gap"] is False
        assert "Most likely gap" not in result.conclusion
        assert "too little evidence" in result.conclusion


def test_the_weakest_prerequisite_is_named_as_the_gap(db_session):
    user, topic, target, prerequisite = _graph_concepts(db_session)
    scopes = _add_prerequisite(db_session, topic, "scopes")
    _answers(db_session, user, prerequisite, False, False, False)
    _answers(db_session, user, scopes, True, False, False)

    result = _diagnose(db_session, user, target)
    assert result.conclusion.startswith("Most likely gap: Closures")
    # The evidence is in, even though there is nothing further to ask.
    assert result.status == "completed"


def test_mastered_prerequisites_are_not_reported_as_a_gap(db_session):
    user, _topic, target, prerequisite = _graph_concepts(db_session)
    _question(db_session, prerequisite)
    _answers(db_session, user, prerequisite, True, True, True)

    result = _diagnose(db_session, user, target)
    assert "No likely gap" in result.conclusion
    assert result.status == "completed"
    assert result.selected_question_id is None


def test_running_a_diagnosis_does_not_create_gaps_in_the_profile(db_session):
    user, _topic, target, prerequisite = _graph_concepts(db_session)
    _diagnose(db_session, user, target)
    profile = build_profile(db_session, learner_id=user.id, org_id=None)
    assert profile["mastery"] == []
    assert profile["prerequisite_gaps"] == []


def test_the_profile_lists_a_gap_only_with_enough_evidence(db_session):
    user, _topic, _target, prerequisite = _graph_concepts(db_session)
    # Left behind by diagnoses run before they stopped writing estimates.
    mastery.get_mastery(
        db_session, learner_id=user.id, concept_id=prerequisite.id, org_id=None
    )
    found = []
    for _ in range(3):
        profile = build_profile(db_session, learner_id=user.id, org_id=None)
        found.append((len(profile["mastery"]), len(profile["prerequisite_gaps"])))
        _answers(db_session, user, prerequisite, False)
    assert found == [(0, 0), (1, 0), (1, 1)]


def test_diagnosis_does_not_invent_missing_prerequisites(db_session):
    user, _topic, target, _prereq = _graph_concepts(db_session)
    keys = diagnosis.prerequisite_keys(db_session, target)
    assert keys == ["closures"]
    assert user.id  # user created for FK compliance
