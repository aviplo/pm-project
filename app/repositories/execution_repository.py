"""Database queries for plans and their steps, which are always written together."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.execution_plan import ExecutionPlan
from app.models.execution_step import ExecutionStep


def add_plan(session: AsyncSession, plan: ExecutionPlan) -> None:
    """Adds the plan with the steps it holds."""
    session.add(plan)


async def get_step(session: AsyncSession, plan_id: UUID, step_id: str) -> ExecutionStep:
    """The step of that plan. Raises when there is none, which only a bug can cause."""
    return await session.get_one(ExecutionStep, (plan_id, step_id))
