"""Allow the role `summarizer` on an LLM call.

Revision ID: 0009
Revises: 0008
"""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

CALLS_TABLE = "llm_calls"
ROLE_CONSTRAINT = "ck_llm_calls_role"
ROLES_BEFORE = "'planner', 'synthesizer'"
ROLES_AFTER = f"{ROLES_BEFORE}, 'summarizer'"


def upgrade() -> None:
    op.drop_constraint(ROLE_CONSTRAINT, CALLS_TABLE, type_="check")
    op.create_check_constraint(ROLE_CONSTRAINT, CALLS_TABLE, f"role IN ({ROLES_AFTER})")


def downgrade() -> None:
    # The older version has no such role. The calls are kept, under the planner's role, so
    # the token totals of a task stay what was really spent on it.
    op.execute(f"UPDATE {CALLS_TABLE} SET role = 'planner' WHERE role = 'summarizer'")
    op.drop_constraint(ROLE_CONSTRAINT, CALLS_TABLE, type_="check")
    op.create_check_constraint(ROLE_CONSTRAINT, CALLS_TABLE, f"role IN ({ROLES_BEFORE})")
