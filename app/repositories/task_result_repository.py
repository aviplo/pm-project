"""Database queries for the final results of tasks."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.task_result import TaskResult


def add_result(session: AsyncSession, result: TaskResult) -> None:
    session.add(result)


async def find_result(session: AsyncSession, task_id: UUID) -> TaskResult | None:
    return await session.get(TaskResult, task_id)
