"""The submission use case: store a task and have the work on it start."""

import logging
from collections.abc import Callable
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.task import OutputFormat, TaskConstraints
from app.infra.logging import task_in_the_log
from app.models.task import Task
from app.services import task_service

logger = logging.getLogger(__name__)


def accept_task(
    session: AsyncSession,
    start_work_after_commit: Callable[[UUID], None],
    goal: str,
    constraints: TaskConstraints,
    output_format: OutputFormat,
    deadline_seconds: int | None,
) -> Task:
    task = task_service.submit_task(
        session,
        goal=goal,
        constraints=constraints,
        output_format=output_format,
        deadline_seconds=deadline_seconds,
    )
    with task_in_the_log(task.id):
        # The length and not the text: what a client writes does not belong in the log.
        logger.info(
            "Task submitted (goal characters %d, output format %s)", len(goal), output_format
        )
        if deadline_seconds is not None:
            logger.info("The task has a deadline (seconds %d)", deadline_seconds)
    start_work_after_commit(task.id)
    return task
