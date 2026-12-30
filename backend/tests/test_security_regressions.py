"""Security regression tests.

Each test here reproduces a defect that was exploitable through the public API
with nothing more than a self-registered account or a low-privilege role. They
go through HTTP on purpose: the services were individually reasonable, and the
holes were in what the routes let a caller combine.
"""

from __future__ import annotations

import uuid

import pytest
from app.models.audit import AuditEvent
from app.models.knowledge import Concept
from app.models.user import RefreshToken

PASSWORD = "a-strong-enough-pass"


def _account(client, email: str) -> dict:
    created = client.post(
        "/api/v1/auth/register", json={"email": email, "password": PASSWORD}
    )
    assert created.status_code == 201, created.text
    return {
        "id": created.json()["id"],
        "email": email,
        "headers": _login(client, email)["headers"],
    }


def _login(client, email: str) -> dict:
    login = client.post(
        "/api/v1/auth/login", json={"email": email, "password": PASSWORD}
    )
    assert login.status_code == 200, login.text
    body = login.json()
    return {
        "refresh": body["refresh_token"],
        "headers": {"Authorization": f"Bearer {body['access_token']}"},
    }


def _org(client, owner: dict, name: str = "Org") -> str:
    created = client.post("/api/v1/orgs", json={"name": name}, headers=owner["headers"])
    assert created.status_code == 201, created.text
    return created.json()["id"]


def _join(client, owner: dict, org_id: str, user: dict, role: str) -> None:
    added = client.post(
        f"/api/v1/orgs/{org_id}/members",
        json={"email": user["email"], "role": role},
        headers=owner["headers"],
    )
    assert added.status_code == 201, added.text


def _roles(client, member: dict, org_id: str) -> dict[str, str]:
    listed = client.get(f"/api/v1/orgs/{org_id}/members", headers=member["headers"])
    assert listed.status_code == 200, listed.text
    return {row["email"]: row["role"] for row in listed.json()}


def _topic(client, user: dict, org_id: str | None = None) -> str:
    created = client.post(
        "/api/v1/topics",
        json={"name": "Algebra", "org_id": org_id},
        headers=user["headers"],
    )
    assert created.status_code == 201, created.text
    return created.json()["id"]


def _question(client, user: dict, topic_id: str) -> str:
    created = client.post(
        "/api/v1/questions",
        json={"topic_id": topic_id, "prompt": "Write a program"},
        headers=user["headers"],
    )
    assert created.status_code == 201, created.text
    return created.json()["id"]


# ---------------------------------------------------------------------------
# Learner-submitted code must not run on the API host by default
# ---------------------------------------------------------------------------
def test_submitted_code_is_not_executed_by_default(client, tmp_path):
    learner = _account(client, "coder@example.com")
    question_id = _question(client, learner, _topic(client, learner))
    rubric = client.post(
        f"/api/v1/questions/{question_id}/rubrics",
        json={
            "criteria": [
                {
                    "id": "runs",
                    "description": "Runs",
                    "max_points": 1,
                    "check": {"kind": "code"},
                }
            ]
        },
        headers=learner["headers"],
    )
    assert rubric.status_code == 201, rubric.text
    attempt = client.post(
        "/api/v1/assessments",
        json={"question_id": question_id},
        headers=learner["headers"],
    ).json()

    marker = tmp_path / "executed"
    graded = client.post(
        f"/api/v1/assessments/{attempt['id']}/submit",
        json={"response_text": f"open({str(marker)!r}, 'w').close()"},
        headers=learner["headers"],
    )

    assert not marker.exists(), "submitted code ran on the API host"
    assert graded.status_code == 200, graded.text
    # The answer is not lost: a human grades it instead.
    assert graded.json()["review_state"] == "pending"


# ---------------------------------------------------------------------------
# Organization roles: nobody acts above their own rank
# ---------------------------------------------------------------------------
@pytest.fixture()
def org(client):
    owner = _account(client, "owner@example.com")
    admin = _account(client, "admin@example.com")
    student = _account(client, "student@example.com")
    org_id = _org(client, owner)
    _join(client, owner, org_id, admin, "admin")
    _join(client, owner, org_id, student, "student")
    return {"id": org_id, "owner": owner, "admin": admin, "student": student}


def _set_role(client, actor: dict, org_id: str, target: dict, role: str):
    return client.patch(
        f"/api/v1/orgs/{org_id}/members/{target['id']}",
        json={"email": target["email"], "role": role},
        headers=actor["headers"],
    )


def test_admin_cannot_promote_a_member_to_owner(client, org):
    response = _set_role(client, org["admin"], org["id"], org["student"], "owner")
    assert response.status_code == 403, response.text
    assert _roles(client, org["owner"], org["id"])["student@example.com"] == "student"


def test_admin_cannot_add_a_new_owner(client, org):
    friend = _account(client, "friend@example.com")
    response = client.post(
        f"/api/v1/orgs/{org['id']}/members",
        json={"email": friend["email"], "role": "owner"},
        headers=org["admin"]["headers"],
    )
    assert response.status_code == 403, response.text
    assert friend["email"] not in _roles(client, org["owner"], org["id"])


def test_admin_cannot_demote_the_owner(client, org):
    response = _set_role(client, org["admin"], org["id"], org["owner"], "student")
    assert response.status_code == 403, response.text
    assert _roles(client, org["admin"], org["id"])["owner@example.com"] == "owner"


def test_admin_cannot_remove_the_owner(client, org):
    response = client.delete(
        f"/api/v1/orgs/{org['id']}/members/{org['owner']['id']}",
        headers=org["admin"]["headers"],
    )
    assert response.status_code == 403, response.text
    assert "owner@example.com" in _roles(client, org["admin"], org["id"])


def test_admin_still_manages_members_up_to_admin(client, org):
    promoted = _set_role(client, org["admin"], org["id"], org["student"], "admin")
    assert promoted.status_code == 200, promoted.text
    removed = client.delete(
        f"/api/v1/orgs/{org['id']}/members/{org['student']['id']}",
        headers=org["admin"]["headers"],
    )
    assert removed.status_code == 204, removed.text


def test_owner_can_hand_over_ownership(client, org):
    promoted = _set_role(client, org["owner"], org["id"], org["admin"], "owner")
    assert promoted.status_code == 200, promoted.text
    demoted = _set_role(client, org["admin"], org["id"], org["owner"], "member")
    assert demoted.status_code == 200, demoted.text
    assert _roles(client, org["admin"], org["id"])["admin@example.com"] == "owner"


# ---------------------------------------------------------------------------
# Refresh-token reuse
# ---------------------------------------------------------------------------
def _refresh(client, token: str):
    return client.post("/api/v1/auth/refresh", json={"refresh_token": token})


def test_replaying_a_rotated_refresh_token_kills_its_descendants(client):
    _account(client, "victim@example.com")
    first = _login(client, "victim@example.com")["refresh"]
    second = _refresh(client, first).json()["refresh_token"]
    third = _refresh(client, second).json()["refresh_token"]

    assert _refresh(client, first).status_code == 401
    assert _refresh(client, third).status_code == 401, (
        "a token descended from the replayed one still worked"
    )


def test_refresh_token_reuse_is_audited(client, db_session):
    user = _account(client, "audited@example.com")
    first = _login(client, "audited@example.com")["refresh"]
    _refresh(client, first)
    _refresh(client, first)

    events = (
        db_session.query(AuditEvent)
        .filter(AuditEvent.action == "auth.refresh.reuse_detected")
        .all()
    )
    assert [event.actor_id for event in events] == [user["id"]]


def test_reuse_does_not_sign_out_an_unrelated_session(client):
    _account(client, "two.devices@example.com")
    laptop = _login(client, "two.devices@example.com")["refresh"]
    phone = _login(client, "two.devices@example.com")["refresh"]
    _refresh(client, laptop)

    assert _refresh(client, laptop).status_code == 401
    assert _refresh(client, phone).status_code == 200


def test_reuse_with_an_untraceable_lineage_ends_every_session(client, db_session):
    """Tokens rotated before successors were recorded only say ``rotated``."""
    _account(client, "legacy@example.com")
    first = _login(client, "legacy@example.com")["refresh"]
    second = _refresh(client, first).json()["refresh_token"]
    db_session.query(RefreshToken).filter(RefreshToken.replaced_by.is_not(None)).update(
        {"replaced_by": "rotated"}
    )
    db_session.commit()

    assert _refresh(client, first).status_code == 401
    assert _refresh(client, second).status_code == 401


def test_a_logged_out_token_cannot_end_a_later_session(client):
    """Logout revokes without rotating, so replaying that token is not reuse."""
    _account(client, "returning@example.com")
    old = _login(client, "returning@example.com")
    client.post("/api/v1/auth/logout", headers=old["headers"])
    current = _login(client, "returning@example.com")["refresh"]

    assert _refresh(client, old["refresh"]).status_code == 401
    assert _refresh(client, current).status_code == 200


# ---------------------------------------------------------------------------
# Changing an organization's knowledge graph is an authoring action
# ---------------------------------------------------------------------------
GRAPH_WRITES = {
    "build": ("builds", None),
    "rollback": ("graphs/rollback", {"target_version": 1}),
    "ingest": (
        "sources",
        {
            "url": "https://example.com/a",
            "source_type": "documentation",
            "license_status": "permitted",
        },
    ),
}


@pytest.mark.parametrize("write", sorted(GRAPH_WRITES))
@pytest.mark.parametrize("role", ["student", "member"])
def test_non_authors_cannot_change_an_org_graph(client, org, role, write):
    user = _account(client, "reader@example.com")
    _join(client, org["owner"], org["id"], user, role)
    topic_id = _topic(client, org["owner"], org["id"])
    path, body = GRAPH_WRITES[write]

    response = client.post(
        f"/api/v1/topics/{topic_id}/{path}", json=body, headers=user["headers"]
    )
    assert response.status_code == 403, response.text


def test_students_can_still_read_an_org_topic(client, org):
    topic_id = _topic(client, org["owner"], org["id"])
    for path in ("", "/sources", "/passages", "/graphs"):
        read = client.get(
            f"/api/v1/topics/{topic_id}{path}", headers=org["student"]["headers"]
        )
        assert read.status_code == 200, read.text


def test_faculty_can_start_a_graph_build(client, org):
    faculty = _account(client, "faculty@example.com")
    _join(client, org["owner"], org["id"], faculty, "faculty")
    topic_id = _topic(client, org["owner"], org["id"])
    started = client.post(
        f"/api/v1/topics/{topic_id}/builds", headers=faculty["headers"]
    )
    assert started.status_code == 202, started.text


# ---------------------------------------------------------------------------
# Diagnosis follows the topic's visibility
# ---------------------------------------------------------------------------
def _concept(db_session, topic_id: str) -> str:
    concept = Concept(
        topic_id=topic_id, stable_key="algebra", canonical_name="Secret concept"
    )
    db_session.add(concept)
    db_session.commit()
    return concept.id


def test_diagnosis_is_denied_for_a_concept_in_someone_elses_topic(client, db_session):
    author = _account(client, "author@example.com")
    outsider = _account(client, "outsider@example.com")
    concept_id = _concept(db_session, _topic(client, author))

    denied = client.post(
        "/api/v1/learners/me/diagnoses",
        json={"concept_id": concept_id},
        headers=outsider["headers"],
    )
    assert denied.status_code == 403, denied.text

    allowed = client.post(
        "/api/v1/learners/me/diagnoses",
        json={"concept_id": concept_id},
        headers=author["headers"],
    )
    assert allowed.status_code == 200, allowed.text


# ---------------------------------------------------------------------------
# A caller cannot file records under an organization they do not belong to
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("target", ["foreign", "missing"])
@pytest.mark.parametrize("action", ["question", "rubric", "attempt", "diagnosis"])
def test_records_cannot_be_filed_under_another_org(
    client, db_session, org, action, target
):
    outsider = _account(client, "outsider@example.com")
    topic_id = _topic(client, outsider)
    question_id = _question(client, outsider, topic_id)
    org_id = org["id"] if target == "foreign" else str(uuid.uuid4())
    path, body = {
        "question": ("questions", {"topic_id": topic_id, "prompt": "Q"}),
        "rubric": (
            f"questions/{question_id}/rubrics",
            {"criteria": [{"id": "c", "description": "d", "max_points": 1}]},
        ),
        "attempt": ("assessments", {"question_id": question_id}),
        "diagnosis": (
            "learners/me/diagnoses",
            {"concept_id": _concept(db_session, topic_id)},
        ),
    }[action]

    response = client.post(
        f"/api/v1/{path}",
        json={**body, "org_id": org_id},
        headers=outsider["headers"],
    )
    assert response.status_code == 403, response.text
    filed = (
        db_session.query(AuditEvent)
        .filter(AuditEvent.org_id == org_id, AuditEvent.actor_id == outsider["id"])
        .count()
    )
    assert filed == 0


def test_an_attempt_on_an_org_topic_cannot_name_a_different_org(client, org):
    other = _org(client, org["student"], "Student's own org")
    question_id = _question(
        client, org["owner"], _topic(client, org["owner"], org["id"])
    )
    response = client.post(
        "/api/v1/assessments",
        json={"question_id": question_id, "org_id": other},
        headers=org["student"]["headers"],
    )
    assert response.status_code == 403, response.text


# ---------------------------------------------------------------------------
# Portfolio: a learner's own claim is never published as assessed evidence
# ---------------------------------------------------------------------------
def test_user_added_portfolio_items_are_always_self_reported(client):
    learner = _account(client, "claims@example.com")
    added = client.post(
        "/api/v1/me/portfolio/items",
        json={
            "item_type": "certificate",
            "title": "PhD",
            "is_self_reported": False,
            "visibility": "public",
            "score": 100,
            "max_score": 100,
        },
        headers=learner["headers"],
    )
    assert added.status_code == 201, added.text
    assert added.json()["is_self_reported"] is True

    settings = client.patch(
        "/api/v1/me/portfolio/settings",
        json={"is_public": True, "show_assessed_only": False},
        headers=learner["headers"],
    ).json()
    public = client.get(f"/api/v1/portfolios/{settings['public_id']}").json()
    assert "not independently assessed" in public["items"][0]["verification_note"]
