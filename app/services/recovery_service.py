"""The restart recovery use case: end the tasks that a restart of the server cut off."""

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories import task_repository
from app.services import task_service

TASK_CUT_BY_A_RESTART_REASON = "The server restarted while the task was running."
STEP_CUT_BY_A_RESTART_REASON = "The server restarted before this step finished."

logger = logging.getLogger(__name__)


async def fail_the_tasks_a_restart_cut_off(session: AsyncSession) -> None:
    """Ends every task that has not ended as failed, and its running steps as cancelled.

    Call it when the server starts, before any work does: nothing is working on a task
    then, so a task that is not in a final status was cut off and would wait for ever.
    Correct for one server only; a second one would fail the tasks the first is running.
    """
    tasks_cut_off = await task_repository.list_tasks_that_have_not_ended(session)
    for task in tasks_cut_off:
        await task_service.mark_as_failed(
            session,
            task.id,
            TASK_CUT_BY_A_RESTART_REASON,
            reason_for_its_running_steps=STEP_CUT_BY_A_RESTART_REASON,
        )
        logger.warning("Task %s was cut off by a restart and is ended as failed", task.id)
    logger.info("Restart recovery ended (tasks ended as failed %d)", len(tasks_cut_off))
