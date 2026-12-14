"""Liveness and readiness checks.

Liveness is deliberately trivial: it only proves the process can serve an HTTP
request. Readiness checks the dependencies a request needs (database and object
storage) and is reported separately so a transient dependency outage does not
cause an orchestrator to restart a healthy process.

Checks never include credentials, connection strings, bucket names, or
exception internals in their response; operators get a stable status and a
short reason, while detailed diagnostics stay in structured logs.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Callable, Optional

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from ..config import Settings, get_settings
from ..logging import get_logger
from .storage import get_object_store

_logger = get_logger("unmist.health")


@dataclass(frozen=True)
class CheckResult:
    ok: bool
    detail: str


def _bounded(
    name: str, fn: Callable[[], CheckResult], timeout_seconds: int
) -> CheckResult:
    """Run a check with a hard wall-clock bound.

    The check runs on a daemon thread so a hung dependency cannot block the
    readiness endpoint indefinitely or prevent process exit. The underlying
    clients also have their own timeouts; this is the last line of defence.
    """
    outcome: list[CheckResult] = []

    def _target() -> None:
        try:
            outcome.append(fn())
        except Exception as exc:  # noqa: BLE001 - readiness must never crash
            _logger.warning("%s readiness check failed: %s", name, type(exc).__name__)
            outcome.append(CheckResult(False, f"{name}_unavailable"))

    thread = threading.Thread(target=_target, name=f"readiness-{name}", daemon=True)
    thread.start()
    thread.join(timeout_seconds)
    if thread.is_alive():
        _logger.warning("%s readiness check timed out after %ss", name, timeout_seconds)
        return CheckResult(False, "timeout")
    return outcome[0] if outcome else CheckResult(False, f"{name}_unavailable")


def check_database(session_factory: sessionmaker[Session]) -> CheckResult:
    """Open a session and execute a trivial query against the configured DB."""
    session = session_factory()
    try:
        session.execute(text("SELECT 1"))
        return CheckResult(True, "ok")
    except Exception as exc:  # noqa: BLE001 - readiness must not crash the process
        _logger.warning("database readiness check failed: %s", type(exc).__name__)
        return CheckResult(False, "database_unavailable")
    finally:
        session.close()


def check_storage(settings: Optional[Settings] = None) -> CheckResult:
    """Verify the configured private object store is reachable."""
    resolved = settings or get_settings()
    try:
        store = get_object_store(resolved)
        store.healthcheck()
        return CheckResult(True, "ok")
    except Exception as exc:  # noqa: BLE001 - readiness must not crash the process
        _logger.warning("storage readiness check failed: %s", type(exc).__name__)
        return CheckResult(False, "storage_unavailable")


def readiness(
    session_factory: sessionmaker[Session], settings: Optional[Settings] = None
) -> dict[str, object]:
    """Return the readiness payload used by ``GET /readyz``."""
    resolved = settings or get_settings()
    timeout = resolved.readiness_timeout_seconds
    checks = {
        "database": _bounded(
            "database", lambda: check_database(session_factory), timeout
        ),
        "storage": _bounded("storage", lambda: check_storage(resolved), timeout),
    }
    ready = all(result.ok for result in checks.values())
    return {
        "status": "ready" if ready else "not_ready",
        "checks": {
            name: {"status": "ok" if result.ok else "error", "detail": result.detail}
            for name, result in checks.items()
        },
    }
