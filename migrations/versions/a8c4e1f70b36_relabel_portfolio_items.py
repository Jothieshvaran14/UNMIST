"""relabel learner-created portfolio items as self-reported

``POST /me/portfolio/items`` used to accept ``is_self_reported: false`` from the
learner, and the public portfolio then presented the entry as assessed evidence.
No server code has ever created a portfolio item, so every existing row is a
learner's own claim and is relabelled as one. Titles, scores and visibility are
untouched.

Data only; the schema does not change. The downgrade is a no-op because the
previous flag values carried no information worth restoring.

Revision ID: a8c4e1f70b36
Revises: f3a9c1d7e2b4
Create Date: 2026-12-30 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a8c4e1f70b36'
down_revision: Union[str, None] = 'f3a9c1d7e2b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    items = sa.table('portfolio_items', sa.column('is_self_reported', sa.Boolean()))
    op.execute(
        items.update()
        .where(items.c.is_self_reported.is_(sa.false()))
        .values(is_self_reported=sa.true())
    )


def downgrade() -> None:
    pass
