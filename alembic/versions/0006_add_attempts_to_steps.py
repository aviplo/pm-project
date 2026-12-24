"""Add the number of LLM calls a step made to the execution steps table.

Revision ID: 0006
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

STEPS_TABLE = "execution_steps"
ATTEMPTS_COLUMN = "attempts"


def upgrade() -> None:
    # Zero for the steps that exist already: how often they were called was not recorded.
    op.add_column(
        STEPS_TABLE,
        sa.Column(ATTEMPTS_COLUMN, sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column(STEPS_TABLE, ATTEMPTS_COLUMN)
