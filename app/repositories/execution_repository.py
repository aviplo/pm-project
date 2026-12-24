"""Database queries for plans and their steps, which are always written together."""

from collections.abc import Collection
from datetime import datetime
from uuid import UUID

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.step import StepStatus
from app.models.execution_plan import ExecutionPlan
from app.models.execution_step import ExecutionStep


def add_plan(session: AsyncSession, plan: ExecutionPlan) -> None:
    """Adds the plan with the steps it holds."""
    session.add(plan)


async def get_step(session: AsyncSession, plan_id: UUID, step_id: str) -> ExecutionStep:
    """The step of that plan. Raises when there is none, which only a bug can cause."""
    return await session.get_one(ExecutionStep, (plan_id, step_id))


async def skip_the_pending_steps(
    session: AsyncSession,
    plan_id: UUID,
    step_ids: Collection[str],
    skipped_at: datetime,
    reason: str,
) -> None:
    """Marks those steps of the plan as skipped, leaving out any that is no longer pending.

    One statement, so the database decides which steps are still pending: when two steps
    fail at the same moment, a step built on both keeps the reason of the first.
    """
    await session.execute(
        update(ExecutionStep)
        .where(
            ExecutionStep.plan_id == plan_id,
            ExecutionStep.id.in_(step_ids),
            ExecutionStep.status == StepStatus.PENDING,
        )
        .values(status=StepStatus.SKIPPED, completed_at=skipped_at, error=reason)
    )


async def cancel_the_running_steps(
    session: AsyncSession, plan_id: UUID, cancelled_at: datetime, reason: str
) -> None:
    """Marks every step of the plan that is still running as cancelled, with the reason."""
    await session.execute(
        update(ExecutionStep)
        .where(ExecutionStep.plan_id == plan_id, ExecutionStep.status == StepStatus.RUNNING)
        .values(status=StepStatus.CANCELLED, completed_at=cancelled_at, error=reason)
    )
