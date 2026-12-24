"""Database queries for tasks."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.task import FINAL_TASK_STATUSES, TaskStatus
from app.models.task import Task


def add_task(session: AsyncSession, task: Task) -> None:
    session.add(task)


async def find_task(session: AsyncSession, task_id: UUID) -> Task | None:
    return await session.get(Task, task_id)


async def find_status(session: AsyncSession, task_id: UUID) -> TaskStatus | None:
    """The status stored now, read from the database even when the session holds the task."""
    return await session.scalar(select(Task.status).where(Task.id == task_id))


async def change_the_status_of_a_task_that_has_not_ended(
    session: AsyncSession,
    task_id: UUID,
    new_status: TaskStatus,
    changed_at: datetime,
    finished_at: datetime | None,
) -> Task | None:
    """Changes the status and returns the task, or returns None and changes nothing when the
    task is in a final status or does not exist.

    One statement, so the database checks the status and writes the new one as one step:
    of two writers that end a task at the same moment, only the first changes the row.
    """
    change = (
        update(Task)
        .where(Task.id == task_id, Task.status.not_in(FINAL_TASK_STATUSES))
        .values(status=new_status, updated_at=changed_at, finished_at=finished_at)
        .returning(Task)
    )
    # A task the session already holds is refreshed with the row as it now is.
    changed_tasks = await session.scalars(change, execution_options={"populate_existing": True})
    return changed_tasks.one_or_none()


async def list_tasks_that_have_not_ended(session: AsyncSession) -> Sequence[Task]:
    """Every task in a status that is not final, oldest first."""
    not_ended = select(Task).where(Task.status.not_in(FINAL_TASK_STATUSES)).order_by(Task.id)
    return (await session.scalars(not_ended)).all()
