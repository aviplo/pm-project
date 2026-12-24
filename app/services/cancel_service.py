"""The cancel use case: stop the work on a task and record that it was cancelled."""

import logging
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.task import TaskStatus
from app.domain.trace import CompletedTraceEntry
from app.infra.logging import task_in_the_log
from app.models.task import Task
from app.services import task_service
from app.services.task_runner import TaskRunner

STEP_CANCELLED_REASON = "The task was cancelled before this step finished."

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CancelledTask:
    task_id: UUID
    status: TaskStatus
    # What the task produced before it stopped, in the order the steps finished.
    completed_steps: list[CompletedTraceEntry]


async def cancel_task(
    session: AsyncSession, task_runner: TaskRunner, task_id: UUID
) -> CancelledTask:
    """Stops the task and returns the steps that completed.

    Cancelling a cancelled task changes nothing and gives the same answer. Raises
    `TaskNotFoundError` for an unknown task and `TaskAlreadyEndedError` for a task that
    completed or failed.
    """
    with task_in_the_log(task_id):
        return await _stop_the_work_and_record_the_cancel(session, task_runner, task_id)


async def _stop_the_work_and_record_the_cancel(
    session: AsyncSession, task_runner: TaskRunner, task_id: UUID
) -> CancelledTask:
    # Stopped first and read afterwards, so the task read here is what the work left
    # behind and nothing can change it any more. The work writes nothing when it is cut.
    await task_runner.cancel_work(task_id)
    task = await task_service.get_task(session, task_id)
    if task.status is TaskStatus.CANCELLED:
        logger.info("The task was cancelled before; nothing changes")
        return _cancelled(task)
    # Refused with `TaskAlreadyEndedError` when the work ended the task before it stopped.
    cancelled_task = await task_service.mark_as_cancelled(session, task_id, STEP_CANCELLED_REASON)
    cancelled = _cancelled(cancelled_task)
    logger.info("Task cancelled (completed steps %d)", len(cancelled.completed_steps))
    return cancelled


def _cancelled(task: Task) -> CancelledTask:
    completed_steps = [
        entry for entry in task.execution_trace if isinstance(entry, CompletedTraceEntry)
    ]
    return CancelledTask(task.id, task.status, completed_steps)
