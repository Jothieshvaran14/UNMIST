"""Read-only knowledge-graph view schemas.

These schemas describe exactly what the graph read endpoint returns: stored
``Concept`` rows as nodes, stored ``ConceptRelationship`` rows as edges, and the
relationship provenance already recorded on those rows. No field is inferred
client-side, and no write contract is defined here.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel


class GraphNodeResponse(BaseModel):
    """One stored concept, plus the caller's own mastery estimate if present."""

    id: str
    topic_id: str
    topic_name: str
    stable_key: str
    canonical_name: str
    definition: Optional[str]
    explanation: Optional[str]
    aliases: list[str]
    difficulty: Optional[float]
    verification_status: str
    last_verified_at: Optional[datetime]
    mastery_probability: Optional[float] = None
    mastery_state: Optional[str] = None
    mastery_model_version: Optional[str] = None
    mastery_evidence_count: Optional[int] = None
    mastery_last_activity_at: Optional[datetime] = None


class GraphEdgeResponse(BaseModel):
    """One stored relationship and its recorded evidence.

    ``status`` is the review state of the edge, not a claim that the
    relationship is true. ``evidence_kinds`` is derived from the stored
    ``evidence`` list so a client can distinguish explicit text from
    co-occurrence without parsing free-form JSON.
    """

    id: str
    from_concept_id: str
    to_concept_id: str
    relationship_type: str
    confidence: float
    status: str
    evidence: list[dict[str, Any]]
    evidence_kinds: list[str]


class GraphTopicResponse(BaseModel):
    id: str
    name: str
    slug: str


class GraphResponse(BaseModel):
    nodes: list[GraphNodeResponse]
    edges: list[GraphEdgeResponse]
    topics: list[GraphTopicResponse]
    relationship_types: list[str]
    total_nodes: int
    total_edges: int
    returned_nodes: int
    returned_edges: int
    truncated: bool
    limit: int
    generated_at: datetime
    relationship_semantics: str
