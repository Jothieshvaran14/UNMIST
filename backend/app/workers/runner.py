"""Standalone worker entrypoint.

Usage::

    python -m app.workers.runner                 # run forever
    python -m app.workers.runner --once          # process a single job
    python -m app.workers.runner --list          # list registered job types
    python -m app.workers.runner --health-check  # container health probe

The worker is a separate process from the API. It never runs migrations; a
one-shot deployment job applies them before API/worker replicas start. Multiple
worker replicas are safe: claims use row-level locking with ``SKIP LOCKED`` on
PostgreSQL and jobs carry leases for crash recovery.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy import text

from ..config import load_settings
from ..db import get_session_factory
from ..logging import configure_logging, get_logger
from ..services import jobs
from . import handlers  # noqa: F401 - ensure handlers are registered

_logger = get_logger("unmist.worker")


def _write_heartbeat(path: Path, status: str, **extra: object) -> None:
    """Atomically publish worker health; never raise from the heartbeat path."""
    payload = {
        "status": status,
        "pid": os.getpid(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        **extra,
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + f".tmp{os.getpid()}")
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        # A health file failure must not stop document processing.
        _logger.warning("could not write worker heartbeat", exc_info=True)


def _heartbeat_loop(
    path: Path, stop_event: threading.Event, interval_seconds: float
) -> None:
    while not stop_event.wait(interval_seconds):
        _write_heartbeat(path, "ok")


def _health_check(path: Path, stale_seconds: int) -> int:
    """Return 0 when the heartbeat is fresh, 1 otherwise."""
    try:
        raw = path.read_text(encoding="utf-8")
        payload = json.loads(raw)
        updated = datetime.fromisoformat(str(payload["updated_at"]))
        age = (datetime.now(timezone.utc) - updated).total_seconds()
    except (OSError, ValueError, KeyError, TypeError):
        return 1
    if payload.get("status") != "ok" or age > stale_seconds:
        return 1
    return 0


def _verify_database() -> None:
    """Fail fast at startup when the database is not reachable."""
    factory = get_session_factory()
    session = factory()
    try:
        session.execute(text("SELECT 1"))
    finally:
        session.close()


def _install_signal_handlers(stop_event: threading.Event) -> None:
    def _handle(signum: int, _frame: object) -> None:
        _logger.info("Shutdown signal received", extra={"signal": signum})
        stop_event.set()

    for name in ("SIGTERM", "SIGINT"):
        sig = getattr(signal, name, None)
        if sig is not None:
            try:
                signal.signal(sig, _handle)
            except (ValueError, OSError):  # pragma: no cover - non-main thread
                pass


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Unmist background worker")
    parser.add_argument("--once", action="store_true", help="Process a single job and exit")
    parser.add_argument("--list", action="store_true", help="List registered job types")
    parser.add_argument("--type", default=None, help="Only process this job type")
    parser.add_argument(
        "--health-check",
        action="store_true",
        help="Check the worker heartbeat file and exit (container health probe)",
    )
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=None,
        help="Seconds between empty-queue polls (default: JOB_POLL_INTERVAL_SECONDS)",
    )
    args = parser.parse_args(argv)

    settings = load_settings()
    configure_logging(settings.log_level)
    health_path = Path(settings.worker_health_file).expanduser()

    if args.list:
        for job_type in jobs.known_job_types():
            print(job_type)
        return 0

    if args.health_check:
        return _health_check(health_path, settings.worker_health_stale_seconds)

    try:
        _verify_database()
    except Exception:  # noqa: BLE001 - startup must fail clearly
        _logger.exception("Worker cannot reach the database; exiting")
        return 1

    factory = get_session_factory()
    poll_interval = (
        args.poll_interval
        if args.poll_interval is not None
        else settings.job_poll_interval_seconds
    )

    if args.once:
        _write_heartbeat(health_path, "ok", mode="once")
        job = jobs.run_once(factory, job_type=args.type)
        if job is None:
            _logger.info("No pending jobs")
        else:
            _logger.info("Processed job", extra={"job_id": job.id, "status": job.status})
        _write_heartbeat(health_path, "ok", mode="once")
        return 0

    stop_event = threading.Event()
    _install_signal_handlers(stop_event)
    _write_heartbeat(health_path, "ok", mode="forever")
    heartbeat_interval = max(5.0, min(30.0, settings.worker_health_stale_seconds / 3))
    heartbeat = threading.Thread(
        target=_heartbeat_loop,
        args=(health_path, stop_event, heartbeat_interval),
        name="unmist-worker-heartbeat",
        daemon=True,
    )
    heartbeat.start()
    _logger.info(
        "Worker starting",
        extra={
            "types": jobs.known_job_types(),
            "poll_interval_seconds": poll_interval,
        },
    )
    try:
        jobs.run_forever(
            factory, poll_interval=poll_interval, stop_event=stop_event
        )
    except KeyboardInterrupt:  # pragma: no cover - interactive use
        stop_event.set()
    finally:
        stop_event.set()
        heartbeat.join(timeout=5)
        _write_heartbeat(health_path, "stopped", mode="forever")
        _logger.info("Worker stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
