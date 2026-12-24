"""Database queries for tasks."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.task import FINAL_TASK_STATUSES
from app.models.task import Task


def add_task(session: AsyncSession, task: Task) -> None:
    session.add(task)


async def find_task(session: AsyncSession, task_id: UUID) -> Task | None:
    return await session.get(Task, task_id)


async def list_tasks_that_have_not_ended(session: AsyncSession) -> Sequence[Task]:
    """Every task in a status that is not final, oldest first."""
    not_ended = select(Task).where(Task.status.not_in(FINAL_TASK_STATUSES)).order_by(Task.id)
    return (await session.scalars(not_ended)).all()
