"""The task use cases: store a task, read it back and change its status."""

from datetime import UTC, datetime
from uuid import UUID, uuid7

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.task import OutputFormat, TaskConstraints, TaskStatus
from app.errors import TaskNotFoundError
from app.models.task import Task
from app.repositories import task_repository


def submit_task(
    session: AsyncSession,
    goal: str,
    constraints: TaskConstraints,
    output_format: OutputFormat,
) -> Task:
    submitted_at = datetime.now(UTC)
    task = Task(
        # UUIDv7 ids sort by creation time and cannot be guessed from one another.
        id=uuid7(),
        goal=goal,
        # Only the constraints the client sent are stored, not the unset ones as nulls.
        constraints=constraints.model_dump(exclude_unset=True),
        output_format=output_format,
        status=TaskStatus.PENDING,
        created_at=submitted_at,
        updated_at=submitted_at,
    )
    task_repository.add_task(session, task)
    return task


async def get_task(session: AsyncSession, task_id: UUID) -> Task:
    task = await task_repository.find_task(session, task_id)
    if task is None:
        raise TaskNotFoundError(task_id)
    return task


async def mark_as_planning(session: AsyncSession, task_id: UUID) -> Task:
    return await _change_status(session, task_id, TaskStatus.PLANNING)


async def mark_as_executing(session: AsyncSession, task_id: UUID) -> Task:
    return await _change_status(session, task_id, TaskStatus.EXECUTING)


async def mark_as_failed(session: AsyncSession, task_id: UUID, reason: str) -> None:
    task = await _change_status(session, task_id, TaskStatus.FAILED)
    task.error = reason


async def _change_status(session: AsyncSession, task_id: UUID, new_status: TaskStatus) -> Task:
    task = await get_task(session, task_id)
    task.status = new_status
    task.updated_at = datetime.now(UTC)
    return task
