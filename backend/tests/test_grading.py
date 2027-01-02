"""RubricLens grading and sandbox tests."""

from __future__ import annotations

import time

import pytest
from app.config import reset_settings_for_tests
from app.models.learning import AssessmentAttempt, CriterionResult, Question, Rubric
from app.services.learning import checks as checks_service
from app.services.learning import grading, sandbox


@pytest.fixture()
def code_execution(monkeypatch):
    """Opt in to the code sandbox, which is disabled by default."""
    monkeypatch.setenv("CODE_EXECUTION_ENABLED", "true")
    reset_settings_for_tests()
    yield
    reset_settings_for_tests()


def _question(session, prompt="What is 2+2?"):
    from _db_helpers import make_user
    from app.models.knowledge import Topic

    user = make_user(session, email="grading@example.com")
    topic = Topic(name="Arithmetic", slug="arithmetic")
    session.add(topic)
    session.flush()
    question = Question(
        topic_id=topic.id, prompt=prompt, question_type="short_answer", created_by=user.id
    )
    session.add(question)
    session.flush()
    return question


def _rubric(session, question, criteria):
    rubric = Rubric(question_id=question.id, version=1, criteria=criteria)
    session.add(rubric)
    session.flush()
    return rubric


def test_numeric_check_pass_and_fail():
    ok = checks_service.run_check("The answer is 4.", {"kind": "numeric", "expected": 4})
    assert ok.passed
    bad = checks_service.run_check("The answer is 5.", {"kind": "numeric", "expected": 4})
    assert not bad.passed


def test_exact_check_is_case_insensitive():
    ok = checks_service.run_check("  Paris ", {"kind": "exact", "expected": "paris"})
    assert ok.passed
    assert ok.evidence


def test_contains_all_and_any():
    assert checks_service.run_check(
        "It uses caching and indexing", {"kind": "contains_all", "all": ["caching", "indexing"]}
    ).passed
    assert not checks_service.run_check(
        "It uses caching only", {"kind": "contains_all", "all": ["caching", "indexing"]}
    ).passed
    assert checks_service.run_check(
        "It uses caching only", {"kind": "contains_any", "any": ["indexing", "caching"]}
    ).passed


def test_regex_check():
    assert checks_service.run_check(
        "Value: abc123", {"kind": "regex", "pattern": r"abc\d+"}
    ).passed
    assert not checks_service.run_check(
        "Value: xyz", {"kind": "regex", "pattern": r"abc\d+"}
    ).passed


def test_regex_check_cites_the_matched_text():
    result = checks_service.run_check(
        "first line\nx = 42", {"kind": "regex", "pattern": r"^x = \d+$"}
    )
    assert result.passed
    assert result.evidence == {"start": 11, "end": 17, "text": "x = 42"}


def test_regex_check_gives_up_on_catastrophic_backtracking():
    """One author-supplied pattern must not be able to stall the API."""
    started = time.monotonic()
    result = checks_service.run_check(
        "a" * 40 + "!", {"kind": "regex", "pattern": r"^(a+)+$"}
    )
    assert time.monotonic() - started < 5
    assert not result.passed
    assert result.requires_review


def test_regex_check_with_an_unusable_pattern_requires_review():
    for pattern in ("(", 5, ["a"]):
        result = checks_service.run_check("a", {"kind": "regex", "pattern": pattern})
        assert not result.passed
        assert result.requires_review


def test_code_check_goes_to_human_review_when_execution_is_disabled():
    result = checks_service.run_check(
        "", {"kind": "code", "code": "print(42)", "expected_stdout": "42"}
    )
    assert not result.passed
    assert result.requires_review
    assert "disabled" in result.detail


def test_code_check_executes_sandbox(code_execution):
    result = checks_service.run_check(
        "", {"kind": "code", "code": "print(6 * 7)", "expected_stdout": "42"}
    )
    assert result.passed, result.detail
    assert result.evidence.get("stdout", "").strip() == "42"


def test_code_check_detects_failure(code_execution):
    result = checks_service.run_check("", {"kind": "code", "code": "print(1/0)"})
    assert not result.passed


def test_sandbox_rejects_dangerous_construct(code_execution):
    result = sandbox.run_python("import os\nos.system('echo hi')")
    assert result.rejected
    assert "os.system" in result.rejection_reason


def test_prose_evidence_requires_review():
    result = checks_service.run_check(
        "Because of X and Y", {"kind": "prose_evidence", "required_evidence": ["X", "Y"]}
    )
    assert result.requires_review
    assert result.passed

    missing = checks_service.run_check(
        "Because of X", {"kind": "prose_evidence", "required_evidence": ["X", "Y"]}
    )
    assert not missing.passed
    assert missing.requires_review


def test_grade_response_awards_and_withholds_marks(db_session):
    question = _question(db_session)
    rubric = _rubric(
        db_session,
        question,
        [
            {"id": "c1", "description": "Correct value", "max_points": 3,
             "check": {"kind": "numeric", "expected": 4}},
            {"id": "c2", "description": "Mentions caching", "max_points": 2,
             "check": {"kind": "contains_all", "all": ["caching"]}},
        ],
    )
    from _db_helpers import make_user
    user = make_user(db_session, email="attempt@example.com")
    attempt = AssessmentAttempt(question_id=question.id, learner_id=user.id, status="in_progress")
    db_session.add(attempt)
    db_session.flush()

    grading.grade_response(
        db_session, attempt=attempt, rubric=rubric, response_text="It is 4."
    )
    assert attempt.score == 3
    assert attempt.max_score == 5
    assert attempt.status == "graded"
    assert attempt.evaluator_version == grading.EVALUATOR_VERSION
    results = {
        r.criterion_id: r
        for r in db_session.query(CriterionResult)
        .where(CriterionResult.attempt_id == attempt.id)
        .all()
    }
    assert results["c1"].points == 3
    assert results["c2"].points == 0
    assert results["c2"].explanation


def test_multi_element_check_persists_a_span_per_matched_item(db_session):
    from _db_helpers import make_user

    question = _question(db_session)
    rubric = _rubric(
        db_session,
        question,
        [
            {
                "id": "method",
                "description": "Mentions both mechanisms",
                "max_points": 2,
                "check": {"kind": "contains_all", "all": ["caching", "indexing"]},
            }
        ],
    )
    user = make_user(db_session, email="spans@example.com")
    attempt = AssessmentAttempt(question_id=question.id, learner_id=user.id, status="in_progress")
    db_session.add(attempt)
    db_session.flush()

    grading.grade_response(
        db_session,
        attempt=attempt,
        rubric=rubric,
        response_text="Caching and indexing both help.",
    )
    result = (
        db_session.query(CriterionResult)
        .where(CriterionResult.attempt_id == attempt.id)
        .one()
    )
    assert [span["text"] for span in result.evidence_spans] == ["Caching", "indexing"]
