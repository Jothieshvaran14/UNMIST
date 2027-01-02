"""add a renewable lease to jobs

``jobs.heartbeat_at`` is renewed while a handler runs, so a job that takes
longer than its lease is no longer handed to a second worker. It stays NULL for
existing rows, for which the claim time is used as before.

Revision ID: b5d2f8a91c47
Revises: a8c4e1f70b36
Create Date: 2027-01-02 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b5d2f8a91c47'
down_revision: Union[str, None] = 'a8c4e1f70b36'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('jobs') as batch:
        batch.add_column(sa.Column('heartbeat_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('jobs') as batch:
        batch.drop_column('heartbeat_at')
