"""Knowledge graph API routes.

Long-running graph builds are enqueued as durable jobs; the API returns 202 and
the client polls for status. Ingestion is synchronous but bounded by retrieval
limits.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ...db import get_db
from ...errors import AuthorizationError, NotFoundError
from ...models import Topic, User
from ...models.knowledge import Source, SourceDocument, SourcePassage
from ...schemas.common import Page
from ...schemas.knowledge import (
    GraphBuildResponse,
    GraphBuildStatusResponse,
    GraphVersionResponse,
    PassageResponse,
    RollbackRequest,
    SourceIngestRequest,
    SourceIngestResponse,
    SourceSummaryResponse,
    TopicCreateRequest,
    TopicResponse,
)
from ...security.dependencies import get_current_user, get_membership
from ...security.rbac import role_at_least
from ...services import jobs as job_service
from ...services.audit import record_audit
from ...services.knowledge import graph_service, ingestion
from ...services.knowledge.retrieval import RetrievalClient
from ...services.learning import progress as progress_service

router = APIRouter(prefix="/topics", tags=["knowledge"])


def _authorize_topic(session: Session, topic: Topic, user: User) -> None:
    """Guard a topic route. Delegates to the canonical service-layer rule.

    Keeping the decision in :func:`graph_service.authorize_topic_access` means
    the learning routes (which resolve questions through their topic) enforce
    exactly the same policy rather than a second copy of it.
    """
    graph_service.authorize_topic_access(session, topic=topic, user=user)


def _authorize_topic_write(session: Session, topic: Topic, user: User) -> None:
    """Guard a route that changes a topic's sources or published graph.

    Reading an organization topic is open to every member; changing what the
    whole organization sees takes the same authoring role as creating it.
    """
    _authorize_topic(session, topic, user)
    progress_service.authorize_topic_author(session, topic=topic, user=user)


@router.post("", response_model=TopicResponse, status_code=status.HTTP_201_CREATED)
def create_topic(
    payload: TopicCreateRequest,
    actor: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    """Create a personal or organization topic.

    A personal topic (``org_id`` omitted) is private to its creator. An
    organization topic is shared with that organization's members, so creating
    one requires an authoring role (``faculty`` or above) there — a learner
    cannot publish a topic into their organization.
    """
    org_id = payload.org_id
    if org_id is not None and not getattr(actor, "is_superuser", False):
        membership = get_membership(session, actor.id, org_id)
        if membership is None:
            raise AuthorizationError("You are not a member of this organization")
        if not role_at_least(membership.role, "faculty"):
            raise AuthorizationError(
                "Creating an organization topic requires the 'faculty' role or higher"
            )
    elif org_id is not None:
        from ...models.org import Org

        if session.get(Org, org_id) is None:
            raise NotFoundError("Organization not found")

    topic = graph_service.create_topic(
        session,
        actor_id=actor.id,
        org_id=org_id,
        name=payload.name,
        description=payload.description,
    )
    session.commit()
    return topic


@router.get("", response_model=Page[TopicResponse])
def list_topics(
    limit: int = 20,
    offset: int = 0,
    actor: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    from ...api.deps import pagination

    page = pagination(limit=limit, offset=offset)
    # Scoped to the caller: personal topics are the creator's alone, and
    # organization topics are limited to orgs the caller belongs to. Without
    # this the endpoint returned every user's personal topics.
    items, total = graph_service.list_topics(
        session,
        org_id=None,
        limit=page.limit,
        offset=page.offset,
        viewer_id=actor.id,
    )
    return Page.create(
        [TopicResponse.model_validate(item) for item in items], total, page.limit, page.offset
    )


@router.get("/{topic_id}", response_model=TopicResponse)
def get_topic(
    topic_id: str,
    actor: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    topic = graph_service.get_topic(session, topic_id)
    _authorize_topic(session, topic, actor)
    return topic


@router.get("/{topic_id}/sources", response_model=list[SourceSummaryResponse])
def list_topic_sources(
    topic_id: str,
    actor: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    """The source catalogue for a topic, with recorded provenance.

    Ingestion was previously write-only: a user could add a source and then
    never see it again. This returns exactly the provenance captured at
    ingestion time (licence status, publisher, origin, verification state,
    retrieval time) plus how many documents and passages each source
    contributed. Nothing is inferred or enriched.
    """
    topic = graph_service.get_topic(session, topic_id)
    _authorize_topic(session, topic, actor)
    rows = session.execute(
        select(
            Source,
            func.count(func.distinct(SourceDocument.id)),
            func.count(SourcePassage.id),
        )
        .join(SourceDocument, SourceDocument.source_id == Source.id)
        .outerjoin(SourcePassage, SourcePassage.document_id == SourceDocument.id)
        .where(SourceDocument.topic_id == topic.id)
        .group_by(Source.id)
        .order_by(Source.created_at.asc(), Source.id.asc())
    ).all()
    return [
        SourceSummaryResponse(
            id=source.id,
            source_type=source.source_type,
            canonical_url=source.canonical_url,
            publisher=source.publisher,
            title=source.title,
            license_status=source.license_status,
            license_detail=source.license_detail,
            verification_status=source.verification_status,
            retrieved_at=source.retrieved_at,
            document_count=int(document_count),
            passage_count=int(passage_count),
        )
        for source, document_count, passage_count in rows
    ]


@router.get("/{topic_id}/passages", response_model=Page[PassageResponse])
def list_topic_passages(
    topic_id: str,
    limit: int = 20,
    offset: int = 0,
    actor: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    """Paginated evidence passages ingested for a topic.

    Each row carries its locator (where in the document it came from) and the
    provenance of the document and source behind it, so a reader can tell
    observed source text apart from anything the system later inferred.
    """
    from ...api.deps import pagination

    page = pagination(limit=limit, offset=offset)
    topic = graph_service.get_topic(session, topic_id)
    _authorize_topic(session, topic, actor)

    base = (
        session.query(SourcePassage, SourceDocument, Source)
        .join(SourceDocument, SourcePassage.document_id == SourceDocument.id)
        .join(Source, SourceDocument.source_id == Source.id)
        .filter(SourceDocument.topic_id == topic.id)
    )
    total = int(base.count())
    rows = (
        base.order_by(
            SourceDocument.created_at.asc(),
            SourceDocument.id.asc(),
            SourcePassage.locator.asc(),
            SourcePassage.id.asc(),
        )
        .offset(page.offset)
        .limit(page.limit)
        .all()
    )
    items = [
        PassageResponse(
            id=passage.id,
            document_id=document.id,
            locator=passage.locator,
            text=passage.text,
            document_title=document.title,
            source_id=source.id,
            source_title=source.title,
            publisher=source.publisher,
            canonical_url=source.canonical_url,
            license_status=source.license_status,
        )
        for passage, document, source in rows
    ]
    return Page.create(items, total, page.limit, page.offset)


@router.post(
    "/{topic_id}/sources",
    response_model=SourceIngestResponse,
    status_code=status.HTTP_201_CREATED,
)
def ingest_source(
    topic_id: str,
    payload: SourceIngestRequest,
    actor: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    topic = graph_service.get_topic(session, topic_id)
    _authorize_topic_write(session, topic, actor)
    client = RetrievalClient()
    result = ingestion.ingest_url(
        session,
        topic=topic,
        request=ingestion.IngestionRequest(
            url=payload.url,
            source_type=payload.source_type,
            license_status=payload.license_status,
            publisher=payload.publisher,
            title=payload.title,
            license_detail=payload.license_detail,
            access_method=payload.access_method,
            terms_summary=payload.terms_summary,
        ),
        client=client,
    )
    record_audit(
        session,
        action="knowledge.source.ingest",
        actor_id=actor.id,
        org_id=topic.org_id,
        resource_type="source_document",
        resource_id=result["document_id"],
        details={"url": payload.url, "license_status": payload.license_status},
    )
    session.commit()
    return SourceIngestResponse(**result)


@router.post(
    "/{topic_id}/builds",
    response_model=GraphBuildResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_graph_build(
    topic_id: str,
    actor: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    topic = graph_service.get_topic(session, topic_id)
    _authorize_topic_write(session, topic, actor)
    from ...models.knowledge import GraphBuild

    build = GraphBuild(topic_id=topic.id, status="queued", trigger="manual", created_by=actor.id)
    session.add(build)
    session.flush()
    job = job_service.enqueue(
        session,
        job_type="graph.build",
        payload={"topic_id": topic.id, "created_by": actor.id, "build_id": build.id},
        tenant_id=topic.org_id,
        idempotency_key=f"graph.build:{topic.id}:{build.id}",
    )
    record_audit(
        session,
        action="knowledge.graph.build_enqueued",
        actor_id=actor.id,
        org_id=topic.org_id,
        resource_type="graph_build",
        resource_id=build.id,
        details={"job_id": job.id},
    )
    session.commit()
    return GraphBuildResponse(build_id=build.id, job_id=job.id, status=job.status)


@router.get("/{topic_id}/builds/{build_id}", response_model=GraphBuildStatusResponse)
def get_graph_build(
    topic_id: str,
    build_id: str,
    actor: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    from ...models.knowledge import GraphBuild

    topic = graph_service.get_topic(session, topic_id)
    _authorize_topic(session, topic, actor)
    build = session.get(GraphBuild, build_id)
    if build is None or build.topic_id != topic.id:
        raise NotFoundError("Build not found")
    return build


@router.get("/{topic_id}/graphs", response_model=list[GraphVersionResponse])
def list_graph_versions(
    topic_id: str,
    actor: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    topic = graph_service.get_topic(session, topic_id)
    _authorize_topic(session, topic, actor)
    return graph_service.list_graph_versions(session, topic.id)


@router.get("/{topic_id}/graphs/{version}", response_model=GraphVersionResponse)
def get_graph_version(
    topic_id: str,
    version: int,
    actor: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    topic = graph_service.get_topic(session, topic_id)
    _authorize_topic(session, topic, actor)
    return graph_service.get_graph_version(session, topic.id, version)


@router.post("/{topic_id}/graphs/rollback", response_model=GraphVersionResponse)
def rollback_graph(
    topic_id: str,
    payload: RollbackRequest,
    actor: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    topic = graph_service.get_topic(session, topic_id)
    _authorize_topic_write(session, topic, actor)
    restored = graph_service.rollback_to_version(
        session, topic=topic, target_version=payload.target_version, created_by=actor.id
    )
    record_audit(
        session,
        action="knowledge.graph.rollback",
        actor_id=actor.id,
        org_id=topic.org_id,
        resource_type="graph_version",
        resource_id=restored.id,
        details={"target_version": payload.target_version, "new_version": restored.version},
    )
    session.commit()
    return restored
