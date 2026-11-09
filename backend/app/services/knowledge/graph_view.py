"""Read-only knowledge-graph projection.

The graph view is assembled from the *stored* ``Concept`` and
``ConceptRelationship`` rows, not from an immutable version snapshot. Stored
rows carry the ids the rest of the product uses, so a selected node can link to
its real topic detail page and mastery estimates can be joined to it.

Visibility is delegated to :mod:`graph_service`: a personal topic is visible
only to its creator and an organization topic only to members of that
organization. A caller-supplied ``topic_id`` is authorized explicitly rather
than trusted.

Retrieval is bounded. ``limit`` caps concepts, edges are only returned when both
endpoints are in the returned node set, and the response reports the full totals
plus a ``truncated`` flag so the UI can state what it is not showing.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from ...models.knowledge import Concept, ConceptRelationship, Topic
from ...models.learning import MasteryEstimate
from ...models.user import User
from . import graph_service

RELATIONSHIP_SEMANTICS = (
    "Edges are stored rule-derived ConceptRelationship rows produced by the "
    "deterministic extractor. status is the review state, not proof: only "
    "'verified' means a human confirmed the edge. evidence[].kind records "
    "whether the link came from explicit text or passage co-occurrence."
)


def _empty_response(*, limit: int) -> dict:
    return {
        "nodes": [],
        "edges": [],
        "topics": [],
        "relationship_types": [],
        "total_nodes": 0,
        "total_edges": 0,
        "returned_nodes": 0,
        "returned_edges": 0,
        "truncated": False,
        "limit": limit,
        "generated_at": datetime.now(timezone.utc),
        "relationship_semantics": RELATIONSHIP_SEMANTICS,
    }


def _mastery_by_concept(
    session: Session, *, learner_id: str, concept_ids: list[str]
) -> dict[str, MasteryEstimate]:
    """The caller's own estimates, keyed by concept.

    A concept can theoretically have estimates in more than one org context.
    The most evidenced row wins so the panel shows a deterministic value; the
    node still carries the model version and evidence count so the UI can label
    the estimate as provisional.
    """
    if not concept_ids:
        return {}
    rows = session.execute(
        select(MasteryEstimate).where(
            MasteryEstimate.learner_id == learner_id,
            MasteryEstimate.concept_id.in_(concept_ids),
        )
    ).scalars().all()
    by_concept: dict[str, MasteryEstimate] = {}
    for estimate in rows:
        current = by_concept.get(estimate.concept_id)
        if current is None or estimate.evidence_count > current.evidence_count:
            by_concept[estimate.concept_id] = estimate
    return by_concept


def build_graph_view(
    session: Session,
    *,
    viewer: User,
    topic_id: Optional[str],
    limit: int,
) -> dict:
    if topic_id is not None:
        topic = graph_service.get_topic(session, topic_id)
        graph_service.authorize_topic_access(session, topic=topic, user=viewer)
        topic_ids = [topic.id]
    else:
        topic_ids = list(
            session.execute(graph_service.visible_topic_ids(viewer.id)).scalars().all()
        )

    if not topic_ids:
        return _empty_response(limit=limit)

    total_nodes = int(
        session.execute(
            select(func.count())
            .select_from(Concept)
            .where(Concept.topic_id.in_(topic_ids))
        ).scalar_one()
    )

    from_concept = aliased(Concept)
    to_concept = aliased(Concept)
    total_edges = int(
        session.execute(
            select(func.count())
            .select_from(ConceptRelationship)
            .join(from_concept, from_concept.id == ConceptRelationship.from_concept_id)
            .join(to_concept, to_concept.id == ConceptRelationship.to_concept_id)
            .where(
                from_concept.topic_id.in_(topic_ids),
                to_concept.topic_id.in_(topic_ids),
            )
        ).scalar_one()
    )

    concept_rows = session.execute(
        select(Concept, Topic)
        .join(Topic, Topic.id == Concept.topic_id)
        .where(Concept.topic_id.in_(topic_ids))
        .order_by(Topic.name.asc(), Concept.canonical_name.asc())
        .limit(limit)
    ).all()

    # Only topics that actually contribute a returned concept are offered as
    # filters. A topic with no extracted concepts has nothing to draw, and the
    # empty state explains that rather than inventing a placeholder node.
    topic_map: dict[str, Topic] = {}
    for concept, topic in concept_rows:
        topic_map[topic.id] = topic

    node_ids = [concept.id for concept, _ in concept_rows]
    edges = []
    if node_ids:
        edges = list(
            session.execute(
                select(ConceptRelationship)
                .where(
                    ConceptRelationship.from_concept_id.in_(node_ids),
                    ConceptRelationship.to_concept_id.in_(node_ids),
                )
                .order_by(
                    ConceptRelationship.relationship_type.asc(),
                    ConceptRelationship.id.asc(),
                )
            ).scalars().all()
        )

    mastery = _mastery_by_concept(
        session, learner_id=viewer.id, concept_ids=node_ids
    )

    nodes_payload = []
    for concept, topic in concept_rows:
        estimate = mastery.get(concept.id)
        nodes_payload.append(
            {
                "id": concept.id,
                "topic_id": concept.topic_id,
                "topic_name": topic.name,
                "stable_key": concept.stable_key,
                "canonical_name": concept.canonical_name,
                "definition": concept.definition,
                "explanation": concept.explanation,
                "aliases": list(concept.aliases or []),
                "difficulty": concept.difficulty,
                "verification_status": concept.verification_status,
                "last_verified_at": concept.last_verified_at,
                "mastery_probability": (
                    estimate.mastery_probability if estimate is not None else None
                ),
                "mastery_state": estimate.state if estimate is not None else None,
                "mastery_model_version": (
                    estimate.model_version if estimate is not None else None
                ),
                "mastery_evidence_count": (
                    estimate.evidence_count if estimate is not None else None
                ),
                "mastery_last_activity_at": (
                    estimate.last_activity_at if estimate is not None else None
                ),
            }
        )

    edges_payload = []
    relationship_types: set[str] = set()
    for edge in edges:
        evidence = list(edge.evidence or [])
        kinds = sorted(
            {
                str(item.get("kind"))
                for item in evidence
                if isinstance(item, dict) and item.get("kind")
            }
        )
        relationship_types.add(edge.relationship_type)
        edges_payload.append(
            {
                "id": edge.id,
                "from_concept_id": edge.from_concept_id,
                "to_concept_id": edge.to_concept_id,
                "relationship_type": edge.relationship_type,
                "confidence": edge.confidence,
                "status": edge.status,
                "evidence": evidence,
                "evidence_kinds": kinds,
            }
        )

    return {
        "nodes": nodes_payload,
        "edges": edges_payload,
        "topics": [
            {"id": topic.id, "name": topic.name, "slug": topic.slug}
            for topic in sorted(topic_map.values(), key=lambda item: item.name.lower())
        ],
        "relationship_types": sorted(relationship_types),
        "total_nodes": total_nodes,
        "total_edges": total_edges,
        "returned_nodes": len(nodes_payload),
        "returned_edges": len(edges_payload),
        "truncated": total_nodes > len(nodes_payload),
        "limit": limit,
        "generated_at": datetime.now(timezone.utc),
        "relationship_semantics": RELATIONSHIP_SEMANTICS,
    }
