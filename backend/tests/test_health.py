"""Liveness and readiness behaviour.

Liveness must stay green during a dependency outage (restarting a healthy
process does not fix a down database). Readiness must report the failing
dependency and return 503.
"""

from __future__ import annotations

import threading

from app.config import load_settings
from app.services import health
from app.services.health import CheckResult, _bounded, readiness
from app.services.storage import ObjectStoreError


def test_liveness_does_not_check_dependencies(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readiness_reports_healthy_dependencies(client, session_factory, monkeypatch):
    import app.main as main_module

    monkeypatch.setattr(main_module, "get_session_factory", lambda: session_factory)
    response = client.get("/readyz")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ready"
    assert body["checks"]["database"]["status"] == "ok"
    assert body["checks"]["storage"]["status"] == "ok"


def test_readiness_fails_when_storage_is_unavailable(session_factory, monkeypatch):
    def broken_store(_settings=None):
        raise ObjectStoreError("nope")

    monkeypatch.setattr(health, "get_object_store", broken_store)
    result = readiness(session_factory, load_settings())
    assert result["status"] == "not_ready"
    assert result["checks"]["storage"] == {
        "status": "error",
        "detail": "storage_unavailable",
    }
    assert result["checks"]["database"]["status"] == "ok"


def test_readiness_fails_when_database_is_unavailable(monkeypatch):
    class BrokenSession:
        def execute(self, *_args, **_kwargs):
            raise RuntimeError("database down")

        def close(self):
            pass

    class BrokenFactory:
        def __call__(self):
            return BrokenSession()

    result = readiness(BrokenFactory(), load_settings())  # type: ignore[arg-type]
    assert result["status"] == "not_ready"
    assert result["checks"]["database"]["status"] == "error"


def test_bounded_check_times_out_without_hanging():
    never = threading.Event()
    try:
        result = _bounded("slow", lambda: (never.wait(10), CheckResult(True, "ok"))[1], 1)
    finally:
        never.set()
    assert result.ok is False
    assert result.detail == "timeout"


def test_healthcheck_does_not_leak_details(session_factory, monkeypatch):
    def broken_store(_settings=None):
        raise RuntimeError("password=hunter2 host=internal-db")

    monkeypatch.setattr(health, "get_object_store", broken_store)
    result = readiness(session_factory, load_settings())
    serialized = str(result)
    assert "hunter2" not in serialized
    assert "internal-db" not in serialized
