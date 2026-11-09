"""Batch B read APIs: graph view, overview aggregates, profile scoping.

The tests use real rows and the real FastAPI app (via the shared ``client``
fixture) so they exercise authorization and tenant boundaries rather than a
mock. Nothing here asserts invented graph data: every node/edge/value comes
from a row the test created.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.models.documents import DocumentProcessingState
from app.models.knowledge import Concept, ConceptRelationship, Source, SourceDocument, Topic
from app.models.learning import AssessmentAttempt, MasteryEstimate, Question
from app.models.org import Org, OrgMembership
from app.models.retention import RetentionSchedule, ReviewAttempt


def _login(client, email: str) -> dict:
    login = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "correct-horse-battery"},
    )
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def _register(client, email: str) -> tuple[dict, dict]:
    response = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "correct-horse-battery"},
    )
    assert response.status_code == 201, response.text
    user = response.json()
    return user, _login(client, email)


def _topic(session, *, name: str, created_by: str, org_id: str | None = None) -> Topic:
    topic = Topic(
        org_id=org_id,
        name=name,
        slug=name.lower().replace(" ", "-"),
        description=f"{name} description",
        created_by=created_by,
    )
    session.add(topic)
    session.flush()
    return topic


def _concept(session, *, topic: Topic, name: str) -> Concept:
    concept = Concept(
        topic_id=topic.id,
        stable_key=name.lower().replace(" ", "-"),
        canonical_name=name,
        aliases=[],
        definition=f"Definition of {name}",
        misconceptions=[],
        learning_objectives=[],
        verification_status="unverified",
    )
    session.add(concept)
    session.flush()
    return concept


def _edge(
    session,
    *,
    source: Concept,
    target: Concept,
    relationship_type: str = "prerequisite_of",
    status: str = "unverified",
    confidence: float = 0.3,
    kind: str = "text",
) -> ConceptRelationship:
    edge = ConceptRelationship(
        from_concept_id=source.id,
        to_concept_id=target.id,
        relationship_type=relationship_type,
        evidence=[{"passage_id": "passage-1", "kind": kind}],
        confidence=confidence,
        status=status,
    )
    session.add(edge)
    session.flush()
    return edge


def _document(
    session,
    *,
    owner_id: str,
    name: str,
    state: str,
    org_id: str | None = None,
) -> SourceDocument:
    source = Source(
        org_id=org_id,
        source_type="user_upload",
        license_status="permitted",
        verification_status="unverified",
    )
    session.add(source)
    session.flush()
    document = SourceDocument(
        source_id=source.id,
        topic_id=None,
        owner_user_id=owner_id,
        org_id=org_id,
        original_filename=name,
        processing_state=state,
        media_type="application/pdf",
        content_hash=f"hash-{name}",
        size_bytes=100,
        status="stored",
    )
    session.add(document)
    session.flush()
    return document


# ---------------------------------------------------------------------------
# Graph
# ---------------------------------------------------------------------------


def test_graph_returns_stored_nodes_edges_and_provenance(client, db_session, registered_user):
    user = registered_user["user"]
    headers = _login(client, "alice@example.com")

    topic = _topic(db_session, name="Graph Topic", created_by=user["id"])
    first = _concept(db_session, topic=topic, name="Alpha")
    second = _concept(db_session, topic=topic, name="Beta")
    _edge(db_session, source=first, target=second)
    db_session.commit()

    response = client.get("/api/v1/graph", headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total_nodes"] == 2
    assert body["returned_nodes"] == 2
    assert body["total_edges"] == 1
    assert body["truncated"] is False
    assert {node["canonical_name"] for node in body["nodes"]} == {"Alpha", "Beta"}
    assert body["topics"] == [
        {"id": topic.id, "name": "Graph Topic", "slug": "graph-topic"}
    ]
    edge = body["edges"][0]
    assert edge["relationship_type"] == "prerequisite_of"
    assert edge["status"] == "unverified"
    assert edge["confidence"] == 0.3
    assert edge["evidence"] == [{"passage_id": "passage-1", "kind": "text"}]
    assert edge["evidence_kinds"] == ["text"]
    assert "not proof" in body["relationship_semantics"]


def test_graph_topic_filter_authorizes_the_topic(client, db_session, registered_user):
    alice = registered_user["user"]
    alice_headers = _login(client, "alice@example.com")
    bob, bob_headers = _register(client, "bob@example.com")

    topic = _topic(db_session, name="Private Topic", created_by=alice["id"])
    _concept(db_session, topic=topic, name="Secret")
    db_session.commit()

    denied = client.get(
        f"/api/v1/graph?topic_id={topic.id}", headers=bob_headers
    )
    assert denied.status_code == 403, denied.text

    allowed = client.get(
        f"/api/v1/graph?topic_id={topic.id}", headers=alice_headers
    )
    assert allowed.status_code == 200, allowed.text
    assert [node["canonical_name"] for node in allowed.json()["nodes"]] == ["Secret"]
    assert bob["id"] != alice["id"]


def test_graph_hides_org_topics_from_non_members(client, db_session, registered_user):
    alice = registered_user["user"]
    alice_headers = _login(client, "alice@example.com")
    _bob, bob_headers = _register(client, "bob@example.com")

    org = Org(name="Acme", slug="acme")
    db_session.add(org)
    db_session.flush()
    db_session.add(
        OrgMembership(org_id=org.id, user_id=alice["id"], role="member")
    )
    topic = _topic(db_session, name="Org Topic", created_by=alice["id"], org_id=org.id)
    _concept(db_session, topic=topic, name="Shared")
    db_session.commit()

    alice_graph = client.get("/api/v1/graph", headers=alice_headers).json()
    assert [node["canonical_name"] for node in alice_graph["nodes"]] == ["Shared"]

    bob_graph = client.get("/api/v1/graph", headers=bob_headers).json()
    assert bob_graph["nodes"] == []
    assert bob_graph["total_nodes"] == 0


def test_graph_is_bounded_and_reports_truncation(client, db_session, registered_user):
    user = registered_user["user"]
    headers = _login(client, "alice@example.com")
    topic = _topic(db_session, name="Many Concepts", created_by=user["id"])
    for index in range(3):
        _concept(db_session, topic=topic, name=f"Concept {index}")
    db_session.commit()

    bounded = client.get("/api/v1/graph?limit=2", headers=headers)
    assert bounded.status_code == 200, bounded.text
    body = bounded.json()
    assert body["returned_nodes"] == 2
    assert body["total_nodes"] == 3
    assert body["truncated"] is True

    assert client.get("/api/v1/graph?limit=0", headers=headers).status_code == 422
    assert client.get("/api/v1/graph?limit=2001", headers=headers).status_code == 422


def test_graph_unknown_topic_is_not_found(client, registered_user):
    headers = _login(client, "alice@example.com")
    response = client.get("/api/v1/graph?topic_id=does-not-exist", headers=headers)
    assert response.status_code == 404


def test_graph_includes_only_the_callers_mastery(client, db_session, registered_user):
    user = registered_user["user"]
    headers = _login(client, "alice@example.com")
    topic = _topic(db_session, name="Mastery Topic", created_by=user["id"])
    concept = _concept(db_session, topic=topic, name="Alpha")
    db_session.add(
        MasteryEstimate(
            learner_id=user["id"],
            concept_id=concept.id,
            org_id=None,
            mastery_probability=0.42,
            model_version="bkt-provisional-v1",
            evidence_count=3,
            state="failing",
            last_activity_at=datetime.now(timezone.utc),
        )
    )
    db_session.commit()

    body = client.get("/api/v1/graph", headers=headers).json()
    node = body["nodes"][0]
    assert node["mastery_probability"] == 0.42
    assert node["mastery_state"] == "failing"
    assert node["mastery_model_version"] == "bkt-provisional-v1"
    assert node["mastery_evidence_count"] == 3


# ---------------------------------------------------------------------------
# Overview
# ---------------------------------------------------------------------------


def test_overview_reports_real_scoped_metrics(client, db_session, registered_user):
    user = registered_user["user"]
    headers = _login(client, "alice@example.com")

    topic = _topic(db_session, name="Overview Topic", created_by=user["id"])
    concept = _concept(db_session, topic=topic, name="Alpha")
    question = Question(topic_id=topic.id, prompt="What is alpha?", created_by=user["id"])
    db_session.add(question)
    db_session.flush()
    db_session.add(
        AssessmentAttempt(
            question_id=question.id,
            learner_id=user["id"],
            status="graded",
            score=4,
            max_score=5,
            submitted_at=datetime.now(timezone.utc),
        )
    )
    db_session.add(
        RetentionSchedule(
            learner_id=user["id"],
            concept_id=concept.id,
            org_id=None,
            status="learning",
            due_at=datetime.now(timezone.utc) - timedelta(days=1),
        )
    )
    db_session.add(
        ReviewAttempt(
            learner_id=user["id"],
            concept_id=concept.id,
            recalled=True,
            quality=4,
        )
    )
    _document(
        db_session,
        owner_id=user["id"],
        name="done.pdf",
        state=DocumentProcessingState.completed.value,
    )
    _document(
        db_session,
        owner_id=user["id"],
        name="review.pdf",
        state=DocumentProcessingState.review_required.value,
    )
    _document(
        db_session,
        owner_id=user["id"],
        name="queued.pdf",
        state=DocumentProcessingState.queued.value,
    )
    db_session.commit()

    response = client.get("/api/v1/overview", headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()

    metrics = body["metrics"]
    assert metrics["documents_total"] == 3
    assert metrics["documents_processed"] == 1
    assert metrics["documents_processing"] == 1
    assert metrics["documents_needing_review"] == 1
    assert metrics["topics_total"] == 1
    assert metrics["questions_total"] == 1
    assert metrics["assessments_completed"] == 1
    assert metrics["retention_due"] == 1
    assert metrics["topics_needing_attention"] == 0

    kinds = {item["kind"] for item in body["recent_activity"]}
    assert {"assessment", "review", "document"} <= kinds
    assert body["mastery"]["provisional"] is True
    assert "not calibrated" in body["mastery"]["note"]


def test_overview_mastery_distribution_and_topic_comparison(
    client, db_session, registered_user
):
    user = registered_user["user"]
    headers = _login(client, "alice@example.com")

    strong_topic = _topic(db_session, name="Strong Topic", created_by=user["id"])
    weak_topic = _topic(db_session, name="Weak Topic", created_by=user["id"])
    strong = _concept(db_session, topic=strong_topic, name="Strong")
    weak = _concept(db_session, topic=weak_topic, name="Weak")
    db_session.add_all(
        [
            MasteryEstimate(
                learner_id=user["id"],
                concept_id=strong.id,
                org_id=None,
                mastery_probability=0.9,
                evidence_count=4,
                state="demonstrated",
            ),
            MasteryEstimate(
                learner_id=user["id"],
                concept_id=weak.id,
                org_id=None,
                mastery_probability=0.4,
                evidence_count=2,
                state="failing",
            ),
        ]
    )
    db_session.commit()

    body = client.get("/api/v1/overview", headers=headers).json()
    mastery = body["mastery"]
    assert mastery["assessed_concepts"] == 2
    assert mastery["total_evidence"] == 6
    assert {bucket["state"]: bucket["count"] for bucket in mastery["distribution"]} == {
        "demonstrated": 1,
        "failing": 1,
    }
    assert [item["topic_name"] for item in mastery["strong_topics"]] == ["Strong Topic"]
    assert [item["topic_name"] for item in mastery["attention_topics"]] == ["Weak Topic"]
    assert body["metrics"]["topics_needing_attention"] == 1


def test_overview_is_empty_and_honest_for_a_new_account(client):
    _user, headers = _register(client, "fresh@example.com")
    response = client.get("/api/v1/overview", headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["metrics"] == {
        "documents_total": 0,
        "documents_processed": 0,
        "documents_processing": 0,
        "documents_needing_review": 0,
        "topics_total": 0,
        "questions_total": 0,
        "assessments_completed": 0,
        "retention_due": 0,
        "topics_needing_attention": 0,
    }
    assert body["mastery"]["distribution"] == []
    assert body["mastery"]["model_version"] is None
    assert body["recent_activity"] == []


def test_overview_rejects_an_org_the_caller_does_not_belong_to(client, db_session):
    _user, headers = _register(client, "outsider@example.com")
    org = Org(name="Other Org", slug="other-org")
    db_session.add(org)
    db_session.commit()

    response = client.get(f"/api/v1/overview?org_id={org.id}", headers=headers)
    assert response.status_code == 403


def test_profile_does_not_leak_another_users_personal_topic(
    client, db_session, registered_user
):
    alice = registered_user["user"]
    alice_headers = _login(client, "alice@example.com")
    bob, _bob_headers = _register(client, "bob@example.com")

    _topic(db_session, name="Alice Personal", created_by=alice["id"])
    _topic(db_session, name="Bob Personal", created_by=bob["id"])
    db_session.commit()

    body = client.get("/api/v1/me/profile", headers=alice_headers).json()
    names = [topic["name"] for topic in body["topics"]]
    assert names == ["Alice Personal"]
