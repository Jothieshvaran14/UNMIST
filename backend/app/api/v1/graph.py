"""Read-only knowledge-graph view route.

The graph is returned from stored concepts and relationships, scoped to topics
the caller may read. No write or mutation endpoint is exposed here.
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ...db import get_db
from ...models.user import User
from ...schemas.graph import GraphResponse
from ...security.dependencies import get_current_user
from ...services.knowledge import graph_view

router = APIRouter(tags=["graph"])


@router.get("/graph", response_model=GraphResponse)
def get_graph(
    topic_id: Optional[str] = None,
    limit: int = Query(default=500, ge=1, le=2000),
    actor: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    """Return a bounded graph of concepts the caller may read.

    ``topic_id`` narrows to one authorized topic. Without it, the result spans
    every topic visible under the canonical personal/organization rule.
    ``limit`` caps concepts; the response reports full totals and a
    ``truncated`` flag so the UI never implies it is showing everything.
    """
    return graph_view.build_graph_view(
        session, viewer=actor, topic_id=topic_id, limit=limit
    )
