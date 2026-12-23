"""Database queries for tasks."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.task import Task


def add_task(session: AsyncSession, task: Task) -> None:
    session.add(task)


async def find_task(session: AsyncSession, task_id: UUID) -> Task | None:
    return await session.get(Task, task_id)
