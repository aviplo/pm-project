"""The cancel use case: stop the work on a task and record that it was cancelled."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.task import TaskStatus
from app.domain.trace import CompletedTraceEntry
from app.models.task import Task
from app.services import step_service, task_service
from app.services.task_runner import TaskRunner

STEP_CANCELLED_REASON = "The task was cancelled before this step finished."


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
    # Stopped first and read afterwards, so the task read here is what the work left
    # behind and nothing can change it any more. The work writes nothing when it is cut.
    await task_runner.cancel_work(task_id)
    task = await task_service.get_task(session, task_id)
    if task.status is TaskStatus.CANCELLED:
        return _cancelled(task)
    # Refused with `TaskAlreadyEndedError` when the work ended the task before it stopped.
    await task_service.mark_as_cancelled(session, task_id)
    if task.plan is not None:
        await step_service.close_the_running_steps(session, task.plan.id, STEP_CANCELLED_REASON)
    return _cancelled(task)


def _cancelled(task: Task) -> CancelledTask:
    completed_steps = [
        entry for entry in task.execution_trace if isinstance(entry, CompletedTraceEntry)
    ]
    return CancelledTask(task.id, task.status, completed_steps)
