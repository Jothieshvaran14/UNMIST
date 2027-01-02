"""Mastery tracking from a linked question through to the learner's profile.

HTTP-level: a question is linked to a concept by its author, a learner answers
it, and the learner's mastery and review schedule change.
"""

from __future__ import annotations

from app.models.knowledge import Concept, LearningObjective

PASSWORD = "a-strong-enough-pass"

NUMERIC = {
    "id": "answer",
    "description": "States the correct sum",
    "max_points": 2.0,
    "check": {"kind": "numeric", "expected": 4},
}


def _prose(criterion_id: str) -> dict:
    return {
        "id": criterion_id,
        "description": "Explains the reasoning",
        "max_points": 4.0,
        "check": {"kind": "prose_evidence", "required_evidence": ["because"]},
    }


def _register(client, email: str = "author@example.com") -> dict:
    credentials = {"email": email, "password": PASSWORD}
    assert client.post("/api/v1/auth/register", json=credentials).status_code == 201
    login = client.post("/api/v1/auth/login", json=credentials)
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def _topic(client, headers, name: str = "Arithmetic") -> str:
    created = client.post("/api/v1/topics", json={"name": name}, headers=headers)
    assert created.status_code == 201, created.text
    return created.json()["id"]


def _concept(db_session, topic_id: str, name: str = "Addition") -> str:
    concept = Concept(topic_id=topic_id, stable_key=name.lower(), canonical_name=name)
    db_session.add(concept)
    db_session.commit()
    return concept.id


def _create(client, headers, topic_id: str, **extra):
    return client.post(
        "/api/v1/questions",
        json={"topic_id": topic_id, "prompt": "What is 2 + 2?", **extra},
        headers=headers,
    )


def _patch(client, headers, question: dict, **fields):
    return client.patch(
        f"/api/v1/questions/{question['id']}",
        json={"expected_version": question["version"], **fields},
        headers=headers,
    )


def _rubric(client, headers, question_id: str, criteria: list[dict]) -> None:
    created = client.post(
        f"/api/v1/questions/{question_id}/rubrics",
        json={"criteria": criteria},
        headers=headers,
    )
    assert created.status_code == 201, created.text


def _answer(client, headers, question_id: str, text: str) -> dict:
    attempt = client.post(
        "/api/v1/assessments", json={"question_id": question_id}, headers=headers
    ).json()
    graded = client.post(
        f"/api/v1/assessments/{attempt['id']}/submit",
        json={"response_text": text},
        headers=headers,
    )
    assert graded.status_code == 200, graded.text
    return graded.json()


def _mastery(client, headers) -> list[dict]:
    return client.get("/api/v1/learners/me/mastery", headers=headers).json()


def _retention(client, headers) -> list[dict]:
    return client.get("/api/v1/me/profile", headers=headers).json()["retention"]


def _resolve(client, headers, criterion_id: str, score: float) -> None:
    items = client.get("/api/v1/reviews", headers=headers).json()["items"]
    item = next(i for i in items if i["criterion_id"] == criterion_id)
    resolved = client.post(
        f"/api/v1/reviews/{item['id']}/resolve",
        json={"decision": "correct", "score": score, "expected_revision": 0},
        headers=headers,
    )
    assert resolved.status_code == 200, resolved.text


def test_answering_a_linked_question_updates_mastery_and_schedules_a_review(
    client, db_session
):
    author = _register(client)
    topic_id = _topic(client, author)
    concept_id = _concept(db_session, topic_id)
    created = _create(client, author, topic_id, concept_id=concept_id)
    assert created.status_code == 201, created.text
    assert created.json()["concept_id"] == concept_id
    assert created.json()["concept_name"] == "Addition"
    _rubric(client, author, created.json()["id"], [NUMERIC])

    _answer(client, author, created.json()["id"], "4")
    [first] = _mastery(client, author)
    assert first["concept_id"] == concept_id
    assert first["evidence_count"] == 1
    assert first["state"] == "insufficient_evidence"
    [schedule] = _retention(client, author)
    assert schedule["concept_id"] == concept_id
    assert schedule["status"] == "demonstrated"

    _answer(client, author, created.json()["id"], "5")
    [second] = _mastery(client, author)
    assert second["evidence_count"] == 2
    assert second["mastery_probability"] < first["mastery_probability"]


def test_a_concept_from_another_topic_is_rejected(client, db_session):
    author = _register(client)
    topic_id = _topic(client, author)
    foreign = _concept(db_session, _topic(client, author, "Geometry"), "Angles")

    assert _create(client, author, topic_id, concept_id=foreign).status_code == 422
    missing = "00000000-0000-0000-0000-000000000000"
    assert _create(client, author, topic_id, concept_id=missing).status_code == 404

    question = _create(client, author, topic_id).json()
    assert _patch(client, author, question, concept_id=foreign).status_code == 422


def test_concept_and_objective_cannot_be_sent_together(client, db_session):
    author = _register(client)
    topic_id = _topic(client, author)
    concept_id = _concept(db_session, topic_id)
    question = _create(client, author, topic_id).json()
    both = {"concept_id": concept_id, "objective_id": question["objective_id"]}

    assert _create(client, author, topic_id, **both).status_code == 422
    assert _patch(client, author, question, **both).status_code == 422


def test_an_existing_question_can_be_linked_and_unlinked(client, db_session):
    author = _register(client)
    topic_id = _topic(client, author)
    concept_id = _concept(db_session, topic_id)
    question = _create(client, author, topic_id).json()
    assert question["concept_id"] is None

    linked = _patch(client, author, question, concept_id=concept_id).json()
    assert linked["concept_id"] == concept_id

    # Editing something else, or resending the same concept, keeps the link.
    edited = _patch(client, author, linked, prompt="What is 1 + 3?").json()
    assert edited["concept_id"] == concept_id
    same = _patch(client, author, edited, concept_id=concept_id).json()
    assert same["objective_id"] == linked["objective_id"]

    unlinked = _patch(client, author, same, concept_id=None).json()
    assert unlinked["concept_id"] is None
    fetched = client.get(f"/api/v1/questions/{question['id']}", headers=author).json()
    assert fetched["concept_id"] is None


def test_linking_does_not_change_a_question_that_shares_the_objective(
    client, db_session
):
    author = _register(client)
    topic_id = _topic(client, author)
    concept_id = _concept(db_session, topic_id)
    first = _create(client, author, topic_id).json()
    second = _create(
        client, author, topic_id, objective_id=first["objective_id"]
    ).json()

    _patch(client, author, first, concept_id=concept_id)

    shared = db_session.get(LearningObjective, second["objective_id"])
    assert shared.concept_id is None


def test_moving_a_question_can_link_it_to_the_new_topic(client, db_session):
    author = _register(client)
    old_topic = _topic(client, author)
    new_topic = _topic(client, author, "Geometry")
    question = _create(
        client, author, old_topic, concept_id=_concept(db_session, old_topic)
    ).json()
    angles = _concept(db_session, new_topic, "Angles")

    moved = _patch(
        client, author, question, topic_id=new_topic, concept_id=angles
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["concept_id"] == angles


def test_mastery_waits_for_every_human_review(client, db_session):
    """An ungraded essay is not evidence that the learner got it wrong."""
    author = _register(client)
    topic_id = _topic(client, author)
    concept_id = _concept(db_session, topic_id)
    question = _create(client, author, topic_id, concept_id=concept_id).json()
    _rubric(client, author, question["id"], [_prose("first"), _prose("second")])

    graded = _answer(client, author, question["id"], "My reasoning is sound.")
    assert graded["review_state"] == "pending"
    assert _mastery(client, author) == []
    assert _retention(client, author) == []

    _resolve(client, author, "first", 4.0)
    assert _mastery(client, author) == []

    _resolve(client, author, "second", 4.0)
    [estimate] = _mastery(client, author)
    assert estimate["evidence_count"] == 1
    assert estimate["mastery_probability"] > 0.3, "the reviewed score must count"
    assert _retention(client, author)[0]["status"] == "demonstrated"
