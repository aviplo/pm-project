"""Add what a step produces when it runs to the execution steps table.

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

STEPS_TABLE = "execution_steps"
# All nullable: a step that has not run yet has none of them.
RESULT_COLUMNS = (
    sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("output", postgresql.JSONB(), nullable=True),
    sa.Column("input_tokens", sa.Integer(), nullable=True),
    sa.Column("output_tokens", sa.Integer(), nullable=True),
    sa.Column("execution_time_ms", sa.Integer(), nullable=True),
    sa.Column("error", sa.Text(), nullable=True),
)


def upgrade() -> None:
    for column in RESULT_COLUMNS:
        op.add_column(STEPS_TABLE, column)


def downgrade() -> None:
    for column in reversed(RESULT_COLUMNS):
        op.drop_column(STEPS_TABLE, column.name)
