"""Phase E Batch C: question/rubric authoring and human grading review.

These are HTTP-level tests: every assertion is made against the API a client
actually calls, so authorization, validation, persistence, versioning and
audit behaviour are all exercised through the real routes.
"""

from __future__ import annotations

import hashlib

from app.models.audit import AuditEvent
from app.models.knowledge import Source, SourceDocument, SourcePassage

PASSWORD = "a-strong-enough-pass"

CRITERIA = [
    {
        "id": "analysis",
        "description": "Explains the reasoning",
        "max_points": 4.0,
        "check": {"kind": "prose_evidence", "required_evidence": ["because"]},
        "partial_credit": False,
        "acceptable_alternatives": [],
    },
    {
        "id": "method",
        "description": "Names the method",
        "max_points": 2.0,
        "check": {"kind": "prose_evidence", "required_evidence": ["method"]},
        "partial_credit": False,
        "acceptable_alternatives": [],
    },
    {
        "id": "answer",
        "description": "States the correct sum",
        "max_points": 2.0,
        "check": {"kind": "numeric", "expected": 4},
        "partial_credit": False,
        "acceptable_alternatives": ["4", "four"],
    },
]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _register(client, email: str) -> dict:
    created = client.post(
        "/api/v1/auth/register", json={"email": email, "password": PASSWORD}
    )
    assert created.status_code == 201, created.text
    login = client.post(
        "/api/v1/auth/login", json={"email": email, "password": PASSWORD}
    )
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def _org(client, headers, name: str) -> str:
    created = client.post("/api/v1/orgs", json={"name": name}, headers=headers)
    assert created.status_code == 201, created.text
    return created.json()["id"]


def _add_member(client, headers, org_id: str, email: str, role: str) -> None:
    added = client.post(
        f"/api/v1/orgs/{org_id}/members",
        json={"email": email, "role": role},
        headers=headers,
    )
    assert added.status_code == 201, added.text


def _topic(client, headers, name: str, org_id: str | None = None) -> dict:
    payload = {"name": name}
    if org_id is not None:
        payload["org_id"] = org_id
    created = client.post("/api/v1/topics", json=payload, headers=headers)
    assert created.status_code == 201, created.text
    return created.json()


def _question(
    client,
    headers,
    topic_id: str,
    *,
    prompt: str = "What is 2 + 2? Explain your reasoning.",
    question_type: str = "short_answer",
    org_id: str | None = None,
) -> dict:
    payload = {
        "topic_id": topic_id,
        "prompt": prompt,
        "question_type": question_type,
        "reference_answer": "4, because two and two add to four",
        "checks": [{"kind": "numeric", "expected": 4}],
    }
    if org_id is not None:
        payload["org_id"] = org_id
    created = client.post("/api/v1/questions", json=payload, headers=headers)
    assert created.status_code == 201, created.text
    return created.json()


def _rubric(
    client,
    headers,
    question_id: str,
    criteria: list[dict] | None = None,
    org_id: str | None = None,
) -> dict:
    payload = {"criteria": criteria or CRITERIA}
    if org_id is not None:
        payload["org_id"] = org_id
    created = client.post(
        f"/api/v1/questions/{question_id}/rubrics", json=payload, headers=headers
    )
    assert created.status_code == 201, created.text
    return created.json()


def _seed_evidence(db_session, topic_id: str) -> None:
    source = Source(
        source_type="documentation",
        canonical_url="https://example.com/arithmetic",
        license_status="permitted",
        license_detail="CC BY 4.0",
        publisher="Example Press",
        title="Arithmetic notes",
        verification_status="verified",
    )
    db_session.add(source)
    db_session.flush()
    document = SourceDocument(
        source_id=source.id,
        topic_id=topic_id,
        title="Arithmetic notes, chapter 1",
        url="https://example.com/arithmetic",
        media_type="text/html",
        content_hash="e" * 64,
        size_bytes=256,
        extracted_text="Two plus two is four because addition combines quantities.",
        status="extracted",
    )
    db_session.add(document)
    db_session.flush()
    text = "Two plus two is four because addition combines quantities."
    db_session.add(
        SourcePassage(
            document_id=document.id,
            locator="passage:0",
            text=text,
            content_hash=hashlib.sha256(text.encode()).hexdigest(),
        )
    )
    db_session.commit()


def _classroom(client, name: str = "Batch C") -> dict:
    """An org owner, a faculty reviewer, a learner and a reviewable question."""
    owner_email = f"owner-{name.replace(' ', '-')}@example.com"
    faculty_email = f"faculty-{name.replace(' ', '-')}@example.com"
    learner_email = f"learner-{name.replace(' ', '-')}@example.com"
    owner = _register(client, owner_email)
    faculty = _register(client, faculty_email)
    learner = _register(client, learner_email)
    org_id = _org(client, owner, name)
    _add_member(client, owner, org_id, faculty_email, role="faculty")
    _add_member(client, owner, org_id, learner_email, role="student")
    topic = _topic(client, owner, f"{name} topic", org_id=org_id)
    question = _question(client, owner, topic["id"], org_id=org_id)
    rubric = _rubric(client, owner, question["id"], org_id=org_id)
    return {
        "owner": owner,
        "faculty": faculty,
        "learner": learner,
        "org_id": org_id,
        "topic_id": topic["id"],
        "question_id": question["id"],
        "rubric": rubric,
    }


def _submit(client, classroom: dict, answer: str = "It is 4 because the method works.") -> dict:
    started = client.post(
        "/api/v1/assessments",
        json={"question_id": classroom["question_id"], "org_id": classroom["org_id"]},
        headers=classroom["learner"],
    )
    assert started.status_code == 201, started.text
    attempt_id = started.json()["id"]
    graded = client.post(
        f"/api/v1/assessments/{attempt_id}/submit",
        json={"response_text": answer},
        headers=classroom["learner"],
    )
    assert graded.status_code == 200, graded.text
    return graded.json()


def _pending_review(client, headers, classroom: dict) -> dict:
    queue = client.get("/api/v1/reviews?status=pending", headers=headers)
    assert queue.status_code == 200, queue.text
    items = queue.json()["items"]
    return next(
        item
        for item in items
        if item["attempt_id"] and item["criterion_id"] == "analysis"
    )


# ---------------------------------------------------------------------------
# Question authoring
# ---------------------------------------------------------------------------
def test_personal_topic_creator_can_author_without_an_organization(client):
    """A personal author is not forced to create an organization first."""
    author = _register(client, "personal.author@example.com")
    topic = _topic(client, author, "Personal study notes")

    created = client.post(
        "/api/v1/questions",
        json={
            "topic_id": topic["id"],
            "prompt": "Explain why addition is commutative.",
            "question_type": "essay",
            "reference_answer": "a + b = b + a",
            "checks": [],
        },
        headers=author,
    )
    assert created.status_code == 201, created.text
    assert created.json()["reference_visible"] is True
    assert created.json()["version"] == 1


def test_question_update_is_versioned_and_rejects_stale_editors(client):
    author = _register(client, "question.editor@example.com")
    topic = _topic(client, author, "Editable topic")
    question = _question(client, author, topic["id"])

    updated = client.patch(
        f"/api/v1/questions/{question['id']}",
        json={
            "expected_version": 1,
            "prompt": "What is 3 + 3? Explain your reasoning.",
            "reference_answer": "6, because three and three add to six",
            "checks": [{"kind": "numeric", "expected": 6}],
        },
        headers=author,
    )
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["version"] == 2
    assert body["prompt"].startswith("What is 3 + 3?")
    assert body["reference_answer"].startswith("6")
    assert body["checks"][0]["expected"] == 6

    stale = client.patch(
        f"/api/v1/questions/{question['id']}",
        json={"expected_version": 1, "prompt": "Stale overwrite"},
        headers=author,
    )
    assert stale.status_code == 409, stale.text
    assert stale.json()["error"]["code"] == "conflict"


def test_question_update_requires_authorization_and_keeps_learner_redaction(client):
    classroom = _classroom(client, "Question auth")
    outsider = _register(client, "question.outsider@example.com")
    outsider_org = _org(client, outsider, "Outsider org")
    assert outsider_org

    denied = client.patch(
        f"/api/v1/questions/{classroom['question_id']}",
        json={"expected_version": 1, "prompt": "Hijacked"},
        headers=classroom["learner"],
    )
    assert denied.status_code == 403, denied.text

    cross_tenant = client.patch(
        f"/api/v1/questions/{classroom['question_id']}",
        json={"expected_version": 1, "prompt": "Hijacked"},
        headers=outsider,
    )
    assert cross_tenant.status_code in (403, 404), cross_tenant.text

    seen = client.get(
        f"/api/v1/questions/{classroom['question_id']}", headers=classroom["learner"]
    )
    assert seen.status_code == 200, seen.text
    assert seen.json()["reference_visible"] is False
    assert seen.json()["reference_answer"] is None
    assert seen.json()["checks"] == []


def test_question_catalogue_search_and_type_filter_use_real_data(client):
    author = _register(client, "catalogue.search@example.com")
    topic = _topic(client, author, "Search topic")
    _question(
        client,
        author,
        topic["id"],
        prompt="Explain photosynthesis in one paragraph.",
        question_type="essay",
    )
    _question(
        client,
        author,
        topic["id"],
        prompt="Compute 7 * 6.",
        question_type="numeric",
    )

    found = client.get("/api/v1/questions?search=photosynthesis", headers=author)
    assert found.status_code == 200, found.text
    assert found.json()["total"] == 1
    assert "photosynthesis" in found.json()["items"][0]["prompt"]
    assert "reference_answer" not in found.json()["items"][0]

    typed = client.get("/api/v1/questions?question_type=numeric", headers=author)
    assert typed.status_code == 200, typed.text
    assert typed.json()["total"] == 1
    assert typed.json()["items"][0]["question_type"] == "numeric"


# ---------------------------------------------------------------------------
# Rubric authoring and historical integrity
# ---------------------------------------------------------------------------
def test_rubric_editing_creates_a_new_version_and_preserves_attempts(client):
    classroom = _classroom(client, "Rubric versions")
    first = classroom["rubric"]
    assert first["version"] == 1

    graded = _submit(client, classroom)
    assert graded["rubric_version"] == 1
    original_points = {
        row["criterion_id"]: row["points"] for row in graded["criterion_results"]
    }

    updated = client.patch(
        f"/api/v1/questions/{classroom['question_id']}/rubrics/{first['id']}",
        json={
            "org_id": classroom["org_id"],
            "expected_version": 1,
            "criteria": [
                {
                    "id": "answer",
                    "description": "Only the final value",
                    "max_points": 5.0,
                    "check": {"kind": "numeric", "expected": 4},
                    "partial_credit": False,
                    "acceptable_alternatives": [],
                }
            ],
        },
        headers=classroom["owner"],
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["version"] == 2
    assert updated.json()["id"] != first["id"]

    versions = client.get(
        f"/api/v1/questions/{classroom['question_id']}/rubrics",
        headers=classroom["owner"],
    )
    assert versions.status_code == 200, versions.text
    assert [rubric["version"] for rubric in versions.json()] == [2, 1]

    # The historical attempt still points at rubric v1 and its stored result is
    # unchanged; editing the rubric did not rewrite grading context.
    reread = client.get(
        f"/api/v1/assessments/{graded['id']}", headers=classroom["learner"]
    )
    assert reread.status_code == 200, reread.text
    assert reread.json()["rubric_version"] == 1
    assert {
        row["criterion_id"]: row["points"]
        for row in reread.json()["criterion_results"]
    } == original_points

    stale = client.patch(
        f"/api/v1/questions/{classroom['question_id']}/rubrics/{first['id']}",
        json={
            "org_id": classroom["org_id"],
            "expected_version": 1,
            "criteria": [
                {"id": "x", "description": "x", "max_points": 1, "check": {}}
            ],
        },
        headers=classroom["owner"],
    )
    assert stale.status_code == 409, stale.text


def test_rubric_validation_rejects_duplicate_criterion_ids(client):
    author = _register(client, "rubric.validation@example.com")
    topic = _topic(client, author, "Validation topic")
    question = _question(client, author, topic["id"])

    duplicate = client.post(
        f"/api/v1/questions/{question['id']}/rubrics",
        json={
            "criteria": [
                {"id": "same", "description": "One", "max_points": 1, "check": {}},
                {"id": "same", "description": "Two", "max_points": 1, "check": {}},
            ]
        },
        headers=author,
    )
    assert duplicate.status_code == 422, duplicate.text
    assert duplicate.json()["error"]["code"] == "validation_error"


def test_rubric_catalogue_is_authoring_scoped_and_latest_only(client):
    classroom = _classroom(client, "Rubric catalogue")
    first = classroom["rubric"]
    client.patch(
        f"/api/v1/questions/{classroom['question_id']}/rubrics/{first['id']}",
        json={
            "org_id": classroom["org_id"],
            "expected_version": 1,
            "criteria": [
                {"id": "a", "description": "A", "max_points": 1, "check": {}}
            ],
        },
        headers=classroom["owner"],
    )

    owner_catalogue = client.get("/api/v1/rubrics", headers=classroom["owner"])
    assert owner_catalogue.status_code == 200, owner_catalogue.text
    body = owner_catalogue.json()
    assert body["total"] == 1
    assert body["items"][0]["version"] == 2
    assert body["items"][0]["criterion_count"] == 1

    learner_catalogue = client.get("/api/v1/rubrics", headers=classroom["learner"])
    assert learner_catalogue.status_code == 200, learner_catalogue.text
    assert learner_catalogue.json()["items"] == []

    outsider = _register(client, "rubric.catalogue.outsider@example.com")
    denied = client.get(f"/api/v1/rubrics/{first['id']}", headers=outsider)
    assert denied.status_code in (403, 404), denied.text


# ---------------------------------------------------------------------------
# Human review queue and resolution
# ---------------------------------------------------------------------------
def test_review_queue_contains_only_criteria_that_need_human_review(client):
    classroom = _classroom(client, "Queue")
    graded = _submit(client, classroom)

    by_id = {row["criterion_id"]: row for row in graded["criterion_results"]}
    assert by_id["analysis"]["review_status"] == "review"
    assert by_id["method"]["review_status"] == "review"
    assert by_id["answer"]["review_status"] == "auto"
    assert graded["machine_score"] == graded["score"] == 8.0
    assert graded["review_state"] == "pending"

    queue = client.get("/api/v1/reviews", headers=classroom["faculty"])
    assert queue.status_code == 200, queue.text
    body = queue.json()
    assert body["total"] == 2
    assert {item["criterion_id"] for item in body["items"]} == {"analysis", "method"}
    for item in body["items"]:
        assert item["learner_display_name"] is not None or item["learner_id"]
        assert item["question_prompt"].startswith("What is 2 + 2?")
        assert item["machine_points"] >= 0
        assert item["priority"] in {"standard", "low_confidence", "overdue"}

    # A learner has no authorable topic, so the queue is empty rather than
    # exposing another learner's answer.
    learner_queue = client.get("/api/v1/reviews", headers=classroom["learner"])
    assert learner_queue.status_code == 200, learner_queue.text
    assert learner_queue.json()["items"] == []


def test_review_detail_shows_response_machine_result_and_evidence(
    client, db_session
):
    classroom = _classroom(client, "Detail")
    _seed_evidence(db_session, classroom["topic_id"])
    _submit(client, classroom)
    item = _pending_review(client, classroom["faculty"], classroom)

    detail = client.get(f"/api/v1/reviews/{item['id']}", headers=classroom["faculty"])
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert "because" in body["response_text"]
    assert body["criterion"]["description"] == "Explains the reasoning"
    assert body["machine"]["points"] == 4.0
    assert body["machine"]["review_status"] == "review"
    assert body["machine"]["explanation"]
    assert body["review_history"] == []
    assert body["evidence"][0]["text"].startswith("Two plus two is four")
    assert body["evidence"][0]["license_status"] == "permitted"

    denied = client.get(f"/api/v1/reviews/{item['id']}", headers=classroom["learner"])
    assert denied.status_code == 403, denied.text


def test_accepting_a_review_preserves_the_machine_result_and_audits(
    client, db_session
):
    classroom = _classroom(client, "Accept")
    graded = _submit(client, classroom)
    item = _pending_review(client, classroom["faculty"], classroom)

    resolved = client.post(
        f"/api/v1/reviews/{item['id']}/resolve",
        json={
            "decision": "accept",
            "expected_revision": 0,
            "feedback": "The reasoning is sound.",
            "reason": "Checked the cited evidence.",
        },
        headers=classroom["faculty"],
    )
    assert resolved.status_code == 200, resolved.text
    body = resolved.json()
    assert body["review_status"] == "accepted"
    assert body["review_revision"] == 1
    assert body["machine"]["points"] == 4.0
    assert body["review_history"][0]["decision"] == "accept"
    assert body["review_history"][0]["reviewer_id"] is not None
    assert body["review_history"][0]["feedback"] == "The reasoning is sound."

    attempt = client.get(
        f"/api/v1/assessments/{graded['id']}", headers=classroom["learner"]
    )
    assert attempt.status_code == 200, attempt.text
    result = next(
        row
        for row in attempt.json()["criterion_results"]
        if row["criterion_id"] == "analysis"
    )
    assert result["points"] == 4.0  # machine result preserved
    assert result["final_points"] == 4.0
    assert result["review_status"] == "accepted"
    assert result["review_feedback"] == "The reasoning is sound."
    assert attempt.json()["review_state"] == "pending"  # method is still pending

    db_session.expire_all()
    audit = (
        db_session.query(AuditEvent)
        .filter(AuditEvent.action == "learning.review.resolve")
        .one()
    )
    assert audit.actor_id is not None
    assert audit.resource_id == item["id"]
    assert audit.details["decision"] == "accept"
    assert audit.details["machine_points"] == 4.0
    assert "feedback" not in audit.details


def test_correcting_a_score_recomputes_the_final_attempt_score(client):
    classroom = _classroom(client, "Correct")
    graded = _submit(client, classroom)
    item = _pending_review(client, classroom["faculty"], classroom)

    corrected = client.post(
        f"/api/v1/reviews/{item['id']}/resolve",
        json={
            "decision": "correct",
            "score": 1.0,
            "expected_revision": 0,
            "feedback": "The explanation is incomplete.",
        },
        headers=classroom["faculty"],
    )
    assert corrected.status_code == 200, corrected.text
    body = corrected.json()
    assert body["review_status"] == "corrected"
    assert body["machine"]["points"] == 4.0
    assert body["attempt_machine_score"] == 8.0
    assert body["attempt_score"] == 5.0  # 1 (corrected) + 2 + 2

    # Resolve the remaining review item; accepting it keeps the corrected
    # total (1 corrected + 2 accepted + 2 auto = 5 / 8).
    queue = client.get("/api/v1/reviews", headers=classroom["faculty"])
    remaining = next(
        row for row in queue.json()["items"] if row["criterion_id"] == "method"
    )
    accepted = client.post(
        f"/api/v1/reviews/{remaining['id']}/resolve",
        json={"decision": "accept", "expected_revision": 0},
        headers=classroom["faculty"],
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["attempt_score"] == 5.0
    assert accepted.json()["review_state"] == "resolved"

    attempt = client.get(
        f"/api/v1/assessments/{graded['id']}", headers=classroom["learner"]
    )
    assert attempt.json()["score"] == 5.0
    assert attempt.json()["machine_score"] == 8.0
    assert attempt.json()["review_state"] == "resolved"


def test_review_resolution_rejects_invalid_scores_and_duplicate_decisions(client):
    classroom = _classroom(client, "Conflicts")
    _submit(client, classroom)
    item = _pending_review(client, classroom["faculty"], classroom)

    too_high = client.post(
        f"/api/v1/reviews/{item['id']}/resolve",
        json={"decision": "correct", "score": 99, "expected_revision": 0},
        headers=classroom["faculty"],
    )
    assert too_high.status_code == 422, too_high.text

    missing_score = client.post(
        f"/api/v1/reviews/{item['id']}/resolve",
        json={"decision": "correct", "expected_revision": 0},
        headers=classroom["faculty"],
    )
    assert missing_score.status_code == 422, missing_score.text

    wrong_accept = client.post(
        f"/api/v1/reviews/{item['id']}/resolve",
        json={"decision": "accept", "score": 1, "expected_revision": 0},
        headers=classroom["faculty"],
    )
    assert wrong_accept.status_code == 422, wrong_accept.text

    first = client.post(
        f"/api/v1/reviews/{item['id']}/resolve",
        json={"decision": "accept", "expected_revision": 0},
        headers=classroom["faculty"],
    )
    assert first.status_code == 200, first.text

    duplicate = client.post(
        f"/api/v1/reviews/{item['id']}/resolve",
        json={"decision": "accept", "expected_revision": 1},
        headers=classroom["faculty"],
    )
    assert duplicate.status_code == 409, duplicate.text
    assert duplicate.json()["error"]["code"] == "conflict"

    stale = client.post(
        f"/api/v1/reviews/{item['id']}/resolve",
        json={"decision": "accept", "expected_revision": 0},
        headers=classroom["faculty"],
    )
    assert stale.status_code == 409, stale.text


def test_review_resolution_is_denied_to_unauthorized_reviewers(client):
    classroom = _classroom(client, "Denied")
    _submit(client, classroom)
    item = _pending_review(client, classroom["faculty"], classroom)

    outsider = _register(client, "review.outsider@example.com")
    _org(client, outsider, "Other review org")
    denied = client.post(
        f"/api/v1/reviews/{item['id']}/resolve",
        json={"decision": "accept", "expected_revision": 0},
        headers=outsider,
    )
    assert denied.status_code in (403, 404), denied.text

    learner = client.post(
        f"/api/v1/reviews/{item['id']}/resolve",
        json={"decision": "accept", "expected_revision": 0},
        headers=classroom["learner"],
    )
    assert learner.status_code == 403, learner.text
