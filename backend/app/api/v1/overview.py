"""Read-only overview aggregate route.

Counts are computed server-side from owner-, learner-, and visible-topic-scoped
rows. The endpoint does not return predictions or invented history.
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ...db import get_db
from ...models.user import User
from ...schemas.overview import OverviewResponse
from ...security.dependencies import get_current_user
from ...services import overview as overview_service

router = APIRouter(tags=["overview"])


@router.get("/overview", response_model=OverviewResponse)
def get_overview(
    org_id: Optional[str] = None,
    actor: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    """Aggregate the caller's real workspace state.

    Passing ``org_id`` narrows the view to one organization the caller belongs
    to; omitting it covers personal documents plus topics visible through any
    membership. Mastery is returned with its provisional model version.
    """
    return overview_service.build_overview(
        session, learner_id=actor.id, org_id=org_id
    )
