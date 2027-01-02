"""Background job handlers.

Importing this module registers all handlers with the job service.
"""

from __future__ import annotations

from typing import Optional

from ..errors import ValidationError
from ..models.knowledge import GraphBuild, GraphBuildStatus, Topic
from ..services import jobs
from ..services.documents.ingestion import (
    DOCUMENT_OCR_JOB,
    DOCUMENT_PROCESS_JOB,
    DOCUMENT_PURGE_JOB,
    DOCUMENT_SEGMENT_JOB,
    mark_job_abandoned,
)
from ..services.knowledge import concept_extraction, graph_service


@jobs.register_handler("graph.build")
def handle_graph_build(session, job) -> None:
    topic_id = job.payload.get("topic_id")
    if not topic_id:
        raise jobs.PermanentJobError("graph.build job is missing 'topic_id'")
    topic = session.get(Topic, topic_id)
    if topic is None:
        raise jobs.PermanentJobError(f"Topic '{topic_id}' no longer exists")
    build = _requested_build(session, job)
    if build is not None and build.status == GraphBuildStatus.succeeded.value:
        # Redelivered after the worker published but before it could say so.
        return
    extractor = concept_extraction.get_extractor()
    try:
        graph_service.run_graph_build(
            session,
            topic=topic,
            extractor=extractor,
            created_by=job.payload.get("created_by"),
            trigger="job",
            build=build,
        )
    except ValidationError as exc:
        # The sources themselves are the problem; trying again cannot help.
        raise jobs.PermanentJobError(str(exc)) from exc
    except Exception:
        if build is not None and job.attempts < job.max_attempts:
            build.status = "queued"
            session.commit()
        raise


def _requested_build(session, job) -> Optional[GraphBuild]:
    """The build row the API created and the client is polling."""
    build_id = job.payload.get("build_id")
    return session.get(GraphBuild, build_id) if build_id else None


@jobs.register_dead_handler("graph.build")
def handle_dead_graph_build(session, job) -> None:
    build = _requested_build(session, job)
    if build is not None and build.status in {"queued", GraphBuildStatus.running.value}:
        build.status = GraphBuildStatus.failed.value
        build.error = job.error
        build.finished_at = job.finished_at


for _job_type in (DOCUMENT_PROCESS_JOB, DOCUMENT_OCR_JOB, DOCUMENT_SEGMENT_JOB):
    jobs.register_dead_handler(_job_type)(mark_job_abandoned)


@jobs.register_handler(DOCUMENT_PROCESS_JOB)
def handle_document_process(session, job) -> None:
    """Run page preprocessing for an uploaded document.

    The heavy lifting lives in ``DocumentPipeline`` so its transaction
    boundaries, lease checks, and idempotency are testable in isolation. Any
    exception propagates to the queue's retry machinery; permanent input
    errors raise ``PermanentJobError`` to fail fast without burning retries.
    """
    from ..services.documents.pipeline import DocumentPipeline

    DocumentPipeline(session, job).run()


@jobs.register_handler(DOCUMENT_OCR_JOB)
def handle_document_ocr(session, job) -> None:
    """Run handwriting recognition for a preprocessed document.

    Kept separate from ``document.process``: OCR needs an optional ML stack and
    a loaded model, and must never block plain page preparation. Provider
    selection is lazy inside the pipeline, so a skipped or cancelled job never
    loads a model. ``PermanentJobError`` marks capability failures (no provider,
    no model artifact) dead immediately rather than burning the retry budget.
    """
    from ..services.documents.ocr_pipeline import DocumentOcrPipeline

    DocumentOcrPipeline(session, job).run()


@jobs.register_handler(DOCUMENT_SEGMENT_JOB)
def handle_document_segment(session, job) -> None:
    """Derive question/answer candidates from recognized regions.

    Pure rules over already-persisted OCR regions: no model, no download, no
    network, and no LLM (``LLM_PROVIDER=none`` remains the default). Kept
    separate from OCR so structure extraction can be requested and re-run on a
    document whose ``processing_state`` is already terminal.
    """
    from ..services.documents.segmentation_pipeline import (
        DocumentSegmentationPipeline,
    )

    DocumentSegmentationPipeline(session, job).run()


@jobs.register_handler(DOCUMENT_PURGE_JOB)
def handle_document_purge(session, job) -> None:
    """Destroy a deleted document's private artifacts and derived rows.

    Runs only for documents already moved to ``deletion_pending`` by
    ``enqueue_deletion``. Storage objects are removed before their rows so a
    retry still finds the keys, every step is idempotent, and the ``deleted``
    tombstone is written only while this worker still holds the lease — a
    stale worker stops rather than overwriting the new owner's work. Shared
    sources, topics, and other tenants' records are never touched.
    """
    from ..services.documents.purge import DocumentPurgePipeline

    DocumentPurgePipeline(session, job).run()
