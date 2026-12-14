"""Worker entrypoint, heartbeat, and shutdown behaviour."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone

import pytest
from app.models.job import Job, JobStatus
from app.services import jobs
from app.workers import runner


def _write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_health_check_accepts_fresh_heartbeat(tmp_path):
    path = tmp_path / "worker.json"
    runner._write_heartbeat(path, "ok")
    assert runner._health_check(path, 120) == 0


def test_health_check_rejects_stale_heartbeat(tmp_path):
    path = tmp_path / "worker.json"
    _write(
        path,
        {
            "status": "ok",
            "updated_at": (
                datetime.now(timezone.utc) - timedelta(seconds=600)
            ).isoformat(),
        },
    )
    assert runner._health_check(path, 120) == 1


def test_health_check_rejects_stopped_worker(tmp_path):
    path = tmp_path / "worker.json"
    runner._write_heartbeat(path, "stopped")
    assert runner._health_check(path, 120) == 1


@pytest.mark.parametrize("contents", [None, "not json", "{}"])
def test_health_check_rejects_missing_or_corrupt_file(tmp_path, contents):
    path = tmp_path / "worker.json"
    if contents is not None:
        path.write_text(contents, encoding="utf-8")
    assert runner._health_check(path, 120) == 1


def test_heartbeat_is_written_atomically(tmp_path):
    path = tmp_path / "nested" / "worker.json"
    runner._write_heartbeat(path, "ok", mode="test")
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["status"] == "ok"
    assert payload["mode"] == "test"
    assert "pid" in payload
    assert not list(path.parent.glob("*.tmp*"))


def test_list_prints_registered_job_types(capsys):
    assert runner.main(["--list"]) == 0
    output = capsys.readouterr().out
    assert "graph.build" in output


def test_run_forever_returns_promptly_when_stopped(session_factory):
    stop = threading.Event()
    stop.set()
    runner.jobs.run_forever(session_factory, poll_interval=0.01, stop_event=stop)


def test_worker_once_processes_a_job(
    session_factory, db_session, monkeypatch, tmp_path
):
    seen: list[str] = []

    @jobs.register_handler("test.worker_once")
    def _handle(session, job):
        seen.append(job.id)

    job = jobs.enqueue(
        db_session,
        job_type="test.worker_once",
        payload={"n": 1},
        idempotency_key="worker-once-test",
    )
    db_session.commit()

    health_file = tmp_path / "worker.json"
    monkeypatch.setenv("WORKER_HEALTH_FILE", str(health_file))
    monkeypatch.setattr(runner, "get_session_factory", lambda: session_factory)

    assert runner.main(["--once", "--type", "test.worker_once"]) == 0
    assert seen == [job.id]

    db_session.expire_all()
    stored = db_session.get(Job, job.id)
    assert stored is not None
    assert stored.status == JobStatus.succeeded.value
    assert runner._health_check(health_file, 120) == 0


def test_worker_once_reports_no_pending_jobs(
    session_factory, monkeypatch, tmp_path
):
    monkeypatch.setenv("WORKER_HEALTH_FILE", str(tmp_path / "worker.json"))
    monkeypatch.setattr(runner, "get_session_factory", lambda: session_factory)
    assert runner.main(["--once", "--type", "test.no_such_jobs"]) == 0


def test_worker_refuses_to_start_without_database(monkeypatch):
    def broken_factory():
        raise RuntimeError("database down")

    monkeypatch.setattr(runner, "get_session_factory", broken_factory)
    assert runner.main(["--once"]) == 1
