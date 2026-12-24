"""Add the error column to the tasks table.

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("error", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("tasks", "error")
