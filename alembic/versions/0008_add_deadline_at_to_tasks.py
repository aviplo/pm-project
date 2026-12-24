"""Add the time a task's deadline ends to the tasks table.

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

TASKS_TABLE = "tasks"
DEADLINE_COLUMN = "deadline_at"


def upgrade() -> None:
    # Null for the tasks that exist already and for every task sent without a deadline.
    op.add_column(
        TASKS_TABLE, sa.Column(DEADLINE_COLUMN, sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column(TASKS_TABLE, DEADLINE_COLUMN)
