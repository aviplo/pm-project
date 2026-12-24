"""The submission use case: store a task and have the work on it start."""

from collections.abc import Callable
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.task import OutputFormat, TaskConstraints
from app.models.task import Task
from app.services import task_service


def accept_task(
    session: AsyncSession,
    start_work_after_commit: Callable[[UUID], None],
    goal: str,
    constraints: TaskConstraints,
    output_format: OutputFormat,
) -> Task:
    task = task_service.submit_task(
        session, goal=goal, constraints=constraints, output_format=output_format
    )
    start_work_after_commit(task.id)
    return task
