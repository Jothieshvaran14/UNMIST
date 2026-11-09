"""add human grading review state and append-only history

Phase E Batch C adds a human review workflow on top of deterministic grading.

New ``criterion_results`` columns
--------------------------------
``criterion_description`` snapshots the rubric criterion text at grading time.
``final_points``, ``review_decision``, ``review_feedback``, ``review_reason``
and ``review_revision`` hold the human decision without touching the machine
result stored in ``points``/``explanation``/``evidence_spans``.

New ``assessment_attempts`` columns
----------------------------------
``machine_score`` preserves the deterministic total after ``score`` becomes the
final persisted score; ``review_state`` is ``none``/``pending``/``resolved``.

New table
---------
``criterion_reviews`` is append-only review history. ``UNIQUE`` on
``criterion_result_id`` makes the first resolution final and prevents two
concurrent reviewers from both recording a decision.

Additive and backward compatible: new columns are nullable or defaulted, the
new table only references existing tables, and no existing row or constraint
changes.

Revision ID: f3a9c1d7e2b4
Revises: d2f6b81c4e07
Create Date: 2026-11-09 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f3a9c1d7e2b4'
down_revision: Union[str, None] = 'd2f6b81c4e07'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('assessment_attempts', schema=None) as batch_op:
        batch_op.add_column(sa.Column('machine_score', sa.Float(), nullable=True))
        batch_op.add_column(
            sa.Column(
                'review_state',
                sa.String(length=30),
                nullable=False,
                server_default=sa.text("'none'"),
            )
        )

    with op.batch_alter_table('criterion_results', schema=None) as batch_op:
        batch_op.add_column(sa.Column('criterion_description', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('final_points', sa.Float(), nullable=True))
        batch_op.add_column(sa.Column('review_decision', sa.String(length=30), nullable=True))
        batch_op.add_column(sa.Column('review_feedback', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('review_reason', sa.Text(), nullable=True))
        batch_op.add_column(
            sa.Column(
                'review_revision',
                sa.Integer(),
                nullable=False,
                server_default=sa.text('0'),
            )
        )

    op.create_table(
        'criterion_reviews',
        sa.Column('criterion_result_id', sa.String(length=36), nullable=False),
        sa.Column('attempt_id', sa.String(length=36), nullable=False),
        sa.Column('reviewer_id', sa.String(length=36), nullable=True),
        sa.Column('decision', sa.String(length=30), nullable=False),
        sa.Column('previous_points', sa.Float(), nullable=False),
        sa.Column('points', sa.Float(), nullable=False),
        sa.Column('feedback', sa.Text(), nullable=True),
        sa.Column('reason', sa.Text(), nullable=True),
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column(
            'created_at',
            sa.DateTime(timezone=True),
            server_default=sa.text('(CURRENT_TIMESTAMP)'),
            nullable=False,
        ),
        sa.Column(
            'updated_at',
            sa.DateTime(timezone=True),
            server_default=sa.text('(CURRENT_TIMESTAMP)'),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ['attempt_id'], ['assessment_attempts.id'], ondelete='CASCADE'
        ),
        sa.ForeignKeyConstraint(
            ['criterion_result_id'], ['criterion_results.id'], ondelete='CASCADE'
        ),
        sa.ForeignKeyConstraint(['reviewer_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint(
            'criterion_result_id', name='uq_criterion_review_result'
        ),
    )
    with op.batch_alter_table('criterion_reviews', schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f('ix_criterion_reviews_criterion_result_id'),
            ['criterion_result_id'],
            unique=False,
        )
        batch_op.create_index(
            batch_op.f('ix_criterion_reviews_attempt_id'),
            ['attempt_id'],
            unique=False,
        )


def downgrade() -> None:
    with op.batch_alter_table('criterion_reviews', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_criterion_reviews_attempt_id'))
        batch_op.drop_index(batch_op.f('ix_criterion_reviews_criterion_result_id'))
    op.drop_table('criterion_reviews')

    with op.batch_alter_table('criterion_results', schema=None) as batch_op:
        batch_op.drop_column('review_revision')
        batch_op.drop_column('review_reason')
        batch_op.drop_column('review_feedback')
        batch_op.drop_column('review_decision')
        batch_op.drop_column('final_points')
        batch_op.drop_column('criterion_description')

    with op.batch_alter_table('assessment_attempts', schema=None) as batch_op:
        batch_op.drop_column('review_state')
        batch_op.drop_column('machine_score')
