"""Allow the status `cancelled` on an execution step.

Revision ID: 0007
Revises: 0006
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

STEPS_TABLE = "execution_steps"
STATUS_CONSTRAINT = "ck_execution_steps_status"
STATUSES_BEFORE = "'pending', 'running', 'completed', 'failed', 'skipped'"
STATUSES_AFTER = f"{STATUSES_BEFORE}, 'cancelled'"
STEP_CANCELLED_BEFORE_THIS_VERSION = "The step was cancelled."


def upgrade() -> None:
    op.drop_constraint(STATUS_CONSTRAINT, STEPS_TABLE, type_="check")
    op.create_check_constraint(STATUS_CONSTRAINT, STEPS_TABLE, f"status IN ({STATUSES_AFTER})")


def downgrade() -> None:
    # The older version has no such status. A cancelled step did not finish, which there is
    # a failed step; its reason is kept when it has one.
    op.execute(
        f"UPDATE {STEPS_TABLE} SET status = 'failed', "
        f"error = COALESCE(error, '{STEP_CANCELLED_BEFORE_THIS_VERSION}') "
        "WHERE status = 'cancelled'"
    )
    op.drop_constraint(STATUS_CONSTRAINT, STEPS_TABLE, type_="check")
    op.create_check_constraint(STATUS_CONSTRAINT, STEPS_TABLE, f"status IN ({STATUSES_BEFORE})")
