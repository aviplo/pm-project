"""Create the execution plans and execution steps tables.

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

ALLOWED_STEP_STATUSES = "'pending', 'running', 'completed', 'failed', 'skipped'"


def upgrade() -> None:
    op.create_table(
        "execution_plans",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("task_id", sa.Uuid(), sa.ForeignKey("tasks.id"), nullable=False, unique=True),
        sa.Column("parallel_groups", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "execution_steps",
        sa.Column("plan_id", sa.Uuid(), sa.ForeignKey("execution_plans.id"), primary_key=True),
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("agent", sa.Text(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("input", sa.Text(), nullable=False),
        sa.Column("dependencies", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.CheckConstraint(
            f"status IN ({ALLOWED_STEP_STATUSES})", name="ck_execution_steps_status"
        ),
    )


def downgrade() -> None:
    op.drop_table("execution_steps")
    op.drop_table("execution_plans")
