"""Database queries for plans and their steps, which are always written together."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.execution_plan import ExecutionPlan


def add_plan(session: AsyncSession, plan: ExecutionPlan) -> None:
    """Adds the plan with the steps it holds."""
    session.add(plan)
