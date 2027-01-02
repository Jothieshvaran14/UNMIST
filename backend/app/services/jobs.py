"""Durable background job queue.

Jobs are persisted in the database, so accepted work survives worker restarts.
Delivery is at-least-once; handlers must be idempotent. Jobs carry an
``idempotency_key`` with a unique constraint to prevent duplicate submission.
"""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Callable, Iterator, Optional

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from ..config import get_settings
from ..logging import get_logger
from ..models.job import Job, JobStatus

JobHandler = Callable[[Session, Job], None]

_HANDLERS: dict[str, JobHandler] = {}
_DEAD_HANDLERS: dict[str, JobHandler] = {}


class PermanentJobError(Exception):
    """A failure that will never succeed on retry (bad input, gone resource).

    The queue marks such jobs ``dead`` immediately instead of burning the
    retry budget, so malformed input cannot spin a worker forever.
    """


def register_handler(job_type: str) -> Callable[[JobHandler], JobHandler]:
    def decorator(func: JobHandler) -> JobHandler:
        _HANDLERS[job_type] = func
        return func

    return decorator


def register_dead_handler(job_type: str) -> Callable[[JobHandler], JobHandler]:
    """Register what to do when a job of this type is given up on.

    It runs in the transaction that marks the job ``dead``, also when the worker
    died and the job's own handler had no chance to record anything.
    """

    def decorator(func: JobHandler) -> JobHandler:
        _DEAD_HANDLERS[job_type] = func
        return func

    return decorator


def known_job_types() -> list[str]:
    return sorted(_HANDLERS)


def enqueue(
    session: Session,
    *,
    job_type: str,
    payload: dict,
    tenant_id: Optional[str] = None,
    idempotency_key: Optional[str] = None,
    available_at: Optional[datetime] = None,
) -> Job:
    """Create a job, or return the existing job for a repeated idempotency key."""
    if idempotency_key:
        existing = session.execute(
            select(Job).where(Job.idempotency_key == idempotency_key)
        ).scalar_one_or_none()
        if existing is not None:
            return existing

    settings = get_settings()
    job = Job(
        job_type=job_type,
        tenant_id=tenant_id,
        payload=payload,
        status=JobStatus.pending.value,
        max_attempts=settings.job_max_attempts,
        idempotency_key=idempotency_key,
        available_at=available_at or datetime.now(timezone.utc),
    )
    session.add(job)
    session.flush()
    return job


def claim_next(
    session: Session, *, job_type: Optional[str] = None, now: Optional[datetime] = None
) -> Optional[Job]:
    """Claim the next runnable job, marking it running and counting the attempt.

    Claiming is the single place ``attempts`` is incremented, so a job that
    keeps failing exhausts ``max_attempts`` and dies instead of retrying
    forever. The caller must commit before running the job, or a failure would
    roll the count back. ``started_at`` identifies the claim and ``heartbeat_at``
    is when its lease was last renewed, if it was.
    """
    now = now or datetime.now(timezone.utc)
    query = select(Job).where(
        Job.status == JobStatus.pending.value,
        Job.available_at <= now,
    )
    if job_type:
        query = query.where(Job.job_type == job_type)
    query = query.order_by(Job.created_at.asc()).limit(1)
    # PostgreSQL: skip rows already locked by another worker instead of
    # blocking. This lets several worker replicas claim independent jobs
    # concurrently; the lease (started_at) still protects crash recovery.
    # SQLite has no row-level locking and ignores FOR UPDATE.
    dialect = session.get_bind().dialect.name
    if dialect == "postgresql":
        query = query.with_for_update(skip_locked=True)
    job = session.execute(query).scalar_one_or_none()
    if job is None:
        return None
    job.status = JobStatus.running.value
    job.attempts += 1
    job.started_at = now
    job.heartbeat_at = None
    session.flush()
    return job


def reclaim_expired(
    session: Session, *, lease_seconds: int, now: Optional[datetime] = None
) -> list[str]:
    """Return abandoned running jobs to the queue.

    A job stuck in ``running`` past its lease (worker crash, lost process) is
    reset to ``pending`` so it can be retried. If it has exhausted its attempts
    it is marked ``dead`` rather than looping. Returns affected job ids.
    """
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(seconds=lease_seconds)
    query = select(Job).where(
        Job.status == JobStatus.running.value,
        func.coalesce(Job.heartbeat_at, Job.started_at) <= cutoff,
    )
    # Two workers must not reclaim the same job: the slower one would put it
    # back in the queue after the faster one had already started it again.
    if session.get_bind().dialect.name == "postgresql":
        query = query.with_for_update(skip_locked=True)
    rows = session.execute(query).scalars().all()
    reclaimed: list[str] = []
    for job in rows:
        if job.attempts >= job.max_attempts:
            _bury(
                session,
                job,
                " | ".join(filter(None, [job.error, "lease expired; attempts exhausted"])),
            )
        else:
            job.status = JobStatus.pending.value
            job.available_at = now
        reclaimed.append(job.id)
    session.flush()
    return reclaimed


def _bury(session: Session, job: Job, error: str) -> None:
    """Mark a job ``dead`` and let its type clean up after it."""
    job.status = JobStatus.dead.value
    job.finished_at = datetime.now(timezone.utc)
    job.error = error[:4000]
    on_dead = _DEAD_HANDLERS.get(job.job_type)
    if on_dead is not None:
        on_dead(session, job)
    session.flush()


def mark_succeeded(session: Session, job: Job) -> None:
    job.status = JobStatus.succeeded.value
    job.finished_at = datetime.now(timezone.utc)
    job.error = None
    session.flush()


def mark_failed(
    session: Session, job: Job, error: str, *, retry_delay_seconds: float = 30.0
) -> None:
    if job.attempts >= job.max_attempts:
        _bury(session, job, error)
    else:
        job.error = error[:4000]
        job.status = JobStatus.pending.value
        job.available_at = datetime.now(timezone.utc) + timedelta(seconds=retry_delay_seconds)
    session.flush()


def claim_still_held(
    session: Session, job_id: str, claimed_started_at: Optional[datetime]
) -> bool:
    """True if this worker still owns the lease it took for ``job_id``.

    A job can be reclaimed (lease expired) and re-claimed by another worker
    while this one is still executing. The row is re-read rather than trusted
    from the identity map, because sessions may run with
    ``expire_on_commit=False`` and would otherwise report our own stale copy —
    ``populate_existing`` forces the reload.

    ``started_at`` is compared as well as ``status`` so a job that was
    reclaimed *and* handed straight to a second worker (both copies read
    ``running``) is still correctly recognised as no longer ours.
    """
    fresh = session.execute(
        select(Job).where(Job.id == job_id).execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if fresh is None or fresh.status != JobStatus.running.value:
        return False
    if claimed_started_at is None or fresh.started_at is None:
        return True
    return fresh.started_at.replace(microsecond=0) == claimed_started_at.replace(
        microsecond=0
    )


def _max_run_seconds() -> float:
    """How long a lease is renewed before the job is presumed hung."""
    settings = get_settings()
    return max(
        settings.preprocess_job_timeout_seconds,
        settings.ocr_job_timeout_seconds,
        settings.segment_job_timeout_seconds,
    )


@contextmanager
def _keep_lease(
    session_factory: sessionmaker[Session],
    *,
    job_id: str,
    started_at: Optional[datetime],
    lease_seconds: float,
) -> Iterator[None]:
    """Renew a claim in the background while its handler runs.

    Renewal stops after the longest job time limit, so a hung handler still
    loses its job in the end.
    """
    stop = threading.Event()
    deadline = time.monotonic() + _max_run_seconds()

    def renew() -> None:
        while not stop.wait(lease_seconds / 3) and time.monotonic() < deadline:
            try:
                with session_factory() as session:
                    session.execute(
                        update(Job)
                        .where(
                            Job.id == job_id,
                            Job.status == JobStatus.running.value,
                            Job.started_at == started_at,
                        )
                        .values(heartbeat_at=datetime.now(timezone.utc))
                        .execution_options(synchronize_session=False)
                    )
                    session.commit()
            except Exception:  # noqa: BLE001 - the next renewal may succeed
                get_logger("unmist.jobs").warning(
                    "could not renew job lease", extra={"job_id": job_id}, exc_info=True
                )

    thread = threading.Thread(target=renew, name="unmist-job-lease", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=5)


def run_once(
    session_factory: sessionmaker[Session],
    *,
    job_type: Optional[str] = None,
    lease_seconds: Optional[int] = None,
) -> Optional[Job]:
    """Claim and execute a single job. Returns the job or None if the queue is empty."""
    if lease_seconds is None:
        lease_seconds = get_settings().job_lease_seconds
    session = session_factory()
    try:
        # Reclaim jobs abandoned by a crashed worker before claiming new work.
        reclaim_expired(session, lease_seconds=lease_seconds)
        session.commit()
        job = claim_next(session, job_type=job_type)
        if job is None:
            return None
        handler = _HANDLERS.get(job.job_type)
        if handler is None:
            mark_failed(session, job, f"No handler registered for job type '{job.job_type}'")
            session.commit()
            return job
        job_id, claimed_started_at = job.id, job.started_at
        # Commit the claim before running anything. A handler failure rolls the
        # session back, which would otherwise undo the attempt count and let a
        # failing job retry forever.
        session.commit()
        try:
            with _keep_lease(
                session_factory,
                job_id=job_id,
                started_at=claimed_started_at,
                lease_seconds=lease_seconds,
            ):
                handler(session, job)
            if claim_still_held(session, job.id, claimed_started_at):
                mark_succeeded(session, job)
            else:
                # The lease was reclaimed while the handler ran, so another
                # worker owns this job now. The document pipelines return a
                # short outcome string (rather than raising) when they detect a
                # lost lease, and handlers do not forward it — so without this
                # check a deliberately-abandoned run would still be recorded
                # ``succeeded``. That would suppress the retry the reclaim
                # machinery is about to schedule and leave the document stuck in
                # an in-flight state. Leave the row to the reclaim machinery.
                get_logger("unmist.jobs").warning(
                    "lease lost during execution; not marking job succeeded",
                    extra={"job_id": job.id, "job_type": job.job_type},
                )
                return job
        except PermanentJobError as exc:
            # Input will never succeed on retry; do not burn the retry budget.
            session.rollback()
            if claim_still_held(session, job_id, claimed_started_at):
                _bury(session, job, str(exc))
            session.commit()
            return job
        except Exception as exc:  # noqa: BLE001 - persist the failure, then re-raise
            session.rollback()
            # A worker that lost its lease must not overwrite the new owner's run.
            if claim_still_held(session, job_id, claimed_started_at):
                mark_failed(session, job, f"{type(exc).__name__}: {exc}")
            session.commit()
            raise
        session.commit()
        return job
    finally:
        session.close()


def run_forever(
    session_factory: sessionmaker[Session],
    *,
    poll_interval: float = 1.0,
    stop_event: Optional[threading.Event] = None,
) -> None:
    """Poll the queue until stopped.

    ``stop_event`` is any object exposing ``is_set()``/``wait(timeout)`` (a
    ``threading.Event`` in the worker entrypoint). It makes SIGTERM/SIGINT
    shutdown prompt between jobs instead of waiting for the next sleep to
    finish; a job already running is allowed to complete its transaction.
    """
    while stop_event is None or not stop_event.is_set():
        try:
            run_once(session_factory)
        except Exception:  # noqa: BLE001 - keep the worker alive
            from ..logging import get_logger

            get_logger("unmist.worker").exception("Job execution failed")
        if stop_event is None:
            time.sleep(poll_interval)
        else:
            stop_event.wait(poll_interval)
