"""Phase D: the knowledge-to-assessment journey, over the real HTTP API.

Every test drives the authenticated API (no direct service calls for the
behaviour under test) against the real SQLite session, so what is asserted is
what a client actually receives. The journey covered end to end:

    browse questions -> open one -> read its rubric -> start an attempt ->
    submit -> read criterion-level results -> read the attempt back

Authorization is asserted at each step: catalogue scoping, answer-key
redaction for learners, attempt privacy, and tenant isolation of source
evidence.
"""

from __future__ import annotations

import hashlib

from app.models.knowledge import Source, SourceDocument, SourcePassage

PASSWORD = "a-strong-enough-pass"

RUBRIC_CRITERIA = [
    {
        "id": "answer",
        "description": "States the correct sum",
        "max_points": 2.0,
        "check": {"kind": "numeric", "expected": 4},
        "partial_credit": False,
        "acceptable_alternatives": ["4", "four"],
    },
    {
        "id": "method",
        "description": "Explains the reasoning",
        "max_points": 1.0,
        "check": {"kind": "contains_all", "all": ["add", "two"]},
        "partial_credit": True,
        "acceptable_alternatives": [],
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


def _org(client, headers, name: str = "Phase D Org") -> str:
    created = client.post("/api/v1/orgs", json={"name": name}, headers=headers)
    assert created.status_code == 201, created.text
    return created.json()["id"]


def _add_member(client, headers, org_id: str, email: str, role: str = "student") -> None:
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


def _question(client, headers, topic_id: str, org_id: str | None = None) -> str:
    payload = {
        "topic_id": topic_id,
        "prompt": "What is 2 + 2? Explain your reasoning.",
        "question_type": "short_answer",
        "reference_answer": "4, because two and two add to four",
        "checks": [{"kind": "numeric", "expected": 4}],
    }
    if org_id is not None:
        payload["org_id"] = org_id
    created = client.post("/api/v1/questions", json=payload, headers=headers)
    assert created.status_code == 201, created.text
    return created.json()["id"]


def _rubric(client, headers, question_id: str, org_id: str | None = None) -> dict:
    payload = {"criteria": RUBRIC_CRITERIA}
    if org_id is not None:
        payload["org_id"] = org_id
    created = client.post(
        f"/api/v1/questions/{question_id}/rubrics", json=payload, headers=headers
    )
    assert created.status_code == 201, created.text
    return created.json()


def _classroom(client, org_name: str = "Phase D Org"):
    """An organization with a faculty owner, a learner, and a question.

    Returns (owner_headers, learner_headers, org_id, topic_id, question_id).
    """
    owner = _register(client, f"owner-{org_name}@example.com".replace(" ", "-"))
    learner_email = f"learner-{org_name}@example.com".replace(" ", "-")
    learner = _register(client, learner_email)
    org_id = _org(client, owner, org_name)
    _add_member(client, owner, org_id, learner_email, role="student")
    topic = _topic(client, owner, f"{org_name} topic", org_id=org_id)
    question_id = _question(client, owner, topic["id"], org_id=org_id)
    _rubric(client, owner, question_id, org_id=org_id)
    return owner, learner, org_id, topic["id"], question_id


def _seed_evidence(db_session, topic_id: str) -> None:
    """Insert a source, a document and two passages for ``topic_id``.

    This mirrors what the ingestion service writes (see
    ``tests/_graph_helpers.py``); the route under test is what is being
    verified, not the fetcher.
    """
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
        content_hash="d" * 64,
        size_bytes=256,
        extracted_text="Two plus two is four. Addition combines quantities.",
        status="extracted",
    )
    db_session.add(document)
    db_session.flush()
    for index, text in enumerate(
        ["Two plus two is four.", "Addition combines quantities."]
    ):
        db_session.add(
            SourcePassage(
                document_id=document.id,
                locator=f"passage:{index}",
                text=text,
                content_hash=hashlib.sha256(text.encode()).hexdigest(),
            )
        )
    db_session.commit()


# ---------------------------------------------------------------------------
# Topic visibility and org-topic creation
# ---------------------------------------------------------------------------
def test_org_topic_creation_requires_an_authoring_role(client):
    owner = _register(client, "topic.owner@example.com")
    member = _register(client, "topic.member@example.com")
    org_id = _org(client, owner, "Topic Org")
    _add_member(client, owner, org_id, "topic.member@example.com", role="student")

    refused = client.post(
        "/api/v1/topics", json={"name": "Learner topic", "org_id": org_id}, headers=member
    )
    assert refused.status_code == 403, refused.text

    created = client.post(
        "/api/v1/topics", json={"name": "Faculty topic", "org_id": org_id}, headers=owner
    )
    assert created.status_code == 201, created.text
    assert created.json()["org_id"] == org_id


# ---------------------------------------------------------------------------
# Question catalogue
# ---------------------------------------------------------------------------
def test_question_catalogue_lists_only_visible_questions(client):
    owner, _learner, _org_id, _topic_id, question_id = _classroom(client, "Catalogue")

    listed = client.get("/api/v1/questions", headers=owner)
    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert [item["id"] for item in body["items"]] == [question_id]
    assert body["total"] == 1

    outsider = _register(client, "catalogue.outsider@example.com")
    hidden = client.get("/api/v1/questions", headers=outsider)
    assert hidden.status_code == 200, hidden.text
    assert hidden.json()["items"] == []
    assert hidden.json()["total"] == 0


def test_question_catalogue_filters_by_topic_and_hides_the_answer_key(client):
    owner, _learner, org_id, topic_id, question_id = _classroom(client, "Filter")
    other_topic = _topic(client, owner, "Another topic", org_id=org_id)

    filtered = client.get(
        f"/api/v1/questions?topic_id={topic_id}", headers=owner
    )
    assert filtered.status_code == 200, filtered.text
    assert [item["id"] for item in filtered.json()["items"]] == [question_id]

    empty = client.get(f"/api/v1/questions?topic_id={other_topic['id']}", headers=owner)
    assert empty.status_code == 200, empty.text
    assert empty.json()["items"] == []

    entry = filtered.json()["items"][0]
    assert "reference_answer" not in entry, "the catalogue leaked the answer key"
    assert "checks" not in entry, "the catalogue leaked the grading checks"


# ---------------------------------------------------------------------------
# Answer-key exposure
# ---------------------------------------------------------------------------
def test_question_detail_hides_the_answer_key_from_learners(client):
    owner, learner, _org_id, _topic_id, question_id = _classroom(client, "Exposure")

    seen = client.get(f"/api/v1/questions/{question_id}", headers=learner)
    assert seen.status_code == 200, seen.text
    body = seen.json()
    assert body["prompt"]
    assert body["reference_visible"] is False
    assert body["reference_answer"] is None
    assert body["checks"] == []

    authored = client.get(f"/api/v1/questions/{question_id}", headers=owner)
    assert authored.status_code == 200, authored.text
    assert authored.json()["reference_visible"] is True
    assert "4" in authored.json()["reference_answer"]
    assert authored.json()["checks"][0]["expected"] == 4


def test_rubric_redacts_grading_material_from_learners(client):
    owner, learner, _org_id, _topic_id, question_id = _classroom(client, "Redaction")

    seen = client.get(f"/api/v1/questions/{question_id}/rubrics", headers=learner)
    assert seen.status_code == 200, seen.text
    rubric = seen.json()[0]
    assert rubric["checks_visible"] is False
    for criterion in rubric["criteria"]:
        assert criterion["check"] == {}
        assert criterion["acceptable_alternatives"] == []
        # The learner still sees what they are assessed on.
        assert criterion["description"]
        assert criterion["max_points"] > 0

    authored = client.get(f"/api/v1/questions/{question_id}/rubrics", headers=owner)
    assert authored.status_code == 200, authored.text
    full = authored.json()[0]
    assert full["checks_visible"] is True
    assert full["criteria"][0]["check"]["expected"] == 4


# ---------------------------------------------------------------------------
# The journey: attempt -> deterministic grading -> criterion results
# ---------------------------------------------------------------------------
def test_learner_completes_the_assessment_journey(client):
    _owner, learner, org_id, _topic_id, question_id = _classroom(client, "Journey")

    started = client.post(
        "/api/v1/assessments",
        json={"question_id": question_id, "org_id": org_id},
        headers=learner,
    )
    assert started.status_code == 201, started.text
    attempt = started.json()
    assert attempt["status"] == "in_progress"
    assert attempt["criterion_results"] == []

    graded = client.post(
        f"/api/v1/assessments/{attempt['id']}/submit",
        json={"response_text": "It is 4: you add two and two."},
        headers=learner,
    )
    assert graded.status_code == 200, graded.text
    result = graded.json()
    assert result["status"] == "graded"
    assert result["evaluator_version"] == "deterministic-rubriclens-v1"
    assert result["rubric_version"] == 1
    assert result["score"] == 3.0
    assert result["max_score"] == 3.0

    by_criterion = {row["criterion_id"]: row for row in result["criterion_results"]}
    assert set(by_criterion) == {"answer", "method"}
    answer = by_criterion["answer"]
    assert answer["points"] == 2.0
    assert answer["review_status"] == "auto"
    assert answer["explanation"], "a criterion result must explain itself"
    assert answer["evidence_spans"], "a passing check must cite the response span"
    assert answer["evidence_spans"][0]["text"] == "4"

    method = by_criterion["method"]
    assert method["points"] == 1.0
    # A multi-element check cites each matched item as its own span; it must
    # not collapse into a mapping that the UI cannot render.
    assert [span["text"] for span in method["evidence_spans"]] == ["add", "two"]


def test_attempt_results_survive_a_fresh_read_and_appear_in_history(client):
    _owner, learner, org_id, _topic_id, question_id = _classroom(client, "Persist")

    started = client.post(
        "/api/v1/assessments",
        json={"question_id": question_id, "org_id": org_id},
        headers=learner,
    )
    attempt_id = started.json()["id"]
    client.post(
        f"/api/v1/assessments/{attempt_id}/submit",
        json={"response_text": "It is 4, since two and two add."},
        headers=learner,
    )

    # A fresh read (equivalent to a page refresh or a new login) returns the
    # same persisted result, not a recomputation or an empty shell.
    reread = client.get(f"/api/v1/assessments/{attempt_id}", headers=learner)
    assert reread.status_code == 200, reread.text
    assert reread.json()["status"] == "graded"
    assert reread.json()["score"] == 3.0
    assert len(reread.json()["criterion_results"]) == 2

    history = client.get(
        f"/api/v1/assessments?question_id={question_id}", headers=learner
    )
    assert history.status_code == 200, history.text
    assert history.json()["total"] == 1
    assert history.json()["items"][0]["id"] == attempt_id
    assert history.json()["items"][0]["score"] == 3.0


def test_attempts_are_private_to_their_learner(client):
    owner, learner, org_id, _topic_id, question_id = _classroom(client, "Private")

    started = client.post(
        "/api/v1/assessments",
        json={"question_id": question_id, "org_id": org_id},
        headers=learner,
    )
    attempt_id = started.json()["id"]
    client.post(
        f"/api/v1/assessments/{attempt_id}/submit",
        json={"response_text": "4"},
        headers=learner,
    )

    # The author may read the question, but not another learner's answer.
    read = client.get(f"/api/v1/assessments/{attempt_id}", headers=owner)
    assert read.status_code == 404, read.text

    history = client.get("/api/v1/assessments", headers=owner)
    assert history.status_code == 200, history.text
    assert history.json()["items"] == []


def test_submitting_twice_is_rejected(client):
    _owner, learner, org_id, _topic_id, question_id = _classroom(client, "Twice")

    attempt_id = client.post(
        "/api/v1/assessments",
        json={"question_id": question_id, "org_id": org_id},
        headers=learner,
    ).json()["id"]
    first = client.post(
        f"/api/v1/assessments/{attempt_id}/submit",
        json={"response_text": "4"},
        headers=learner,
    )
    assert first.status_code == 200, first.text

    second = client.post(
        f"/api/v1/assessments/{attempt_id}/submit",
        json={"response_text": "4 again"},
        headers=learner,
    )
    assert second.status_code == 409, second.text
    assert second.json()["error"]["code"] == "conflict"


def test_attempt_idempotency_key_returns_the_same_attempt(client):
    _owner, learner, org_id, _topic_id, question_id = _classroom(client, "Idempotent")

    payload = {
        "question_id": question_id,
        "org_id": org_id,
        "idempotency_key": "phase-d-retry-1",
    }
    first = client.post("/api/v1/assessments", json=payload, headers=learner)
    second = client.post("/api/v1/assessments", json=payload, headers=learner)
    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text
    assert first.json()["id"] == second.json()["id"]

    history = client.get(
        f"/api/v1/assessments?question_id={question_id}", headers=learner
    )
    assert history.json()["total"] == 1


# ---------------------------------------------------------------------------
# Source evidence and provenance
# ---------------------------------------------------------------------------
def test_topic_sources_and_passages_expose_recorded_provenance(client, db_session):
    owner = _register(client, "evidence.owner@example.com")
    topic = _topic(client, owner, "Evidence topic")
    _seed_evidence(db_session, topic["id"])

    sources = client.get(f"/api/v1/topics/{topic['id']}/sources", headers=owner)
    assert sources.status_code == 200, sources.text
    catalogue = sources.json()
    assert len(catalogue) == 1
    source = catalogue[0]
    assert source["license_status"] == "permitted"
    assert source["license_detail"] == "CC BY 4.0"
    assert source["publisher"] == "Example Press"
    assert source["verification_status"] == "verified"
    assert source["document_count"] == 1
    assert source["passage_count"] == 2

    passages = client.get(f"/api/v1/topics/{topic['id']}/passages", headers=owner)
    assert passages.status_code == 200, passages.text
    body = passages.json()
    assert body["total"] == 2
    assert body["limit"] == 20
    first = body["items"][0]
    assert first["text"] == "Two plus two is four."
    assert first["locator"] == "passage:0"
    assert first["document_title"] == "Arithmetic notes, chapter 1"
    assert first["publisher"] == "Example Press"
    assert first["license_status"] == "permitted"


def test_topic_evidence_is_not_readable_across_tenants(client, db_session):
    owner = _register(client, "evidence.private@example.com")
    topic = _topic(client, owner, "Private evidence")
    _seed_evidence(db_session, topic["id"])
    outsider = _register(client, "evidence.outsider@example.com")

    sources = client.get(f"/api/v1/topics/{topic['id']}/sources", headers=outsider)
    assert sources.status_code in (403, 404), sources.text

    passages = client.get(f"/api/v1/topics/{topic['id']}/passages", headers=outsider)
    assert passages.status_code in (403, 404), passages.text
    assert "Two plus two is four." not in passages.text
