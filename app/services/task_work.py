"""The background work of one task, from its submission to its end."""

import logging
from collections.abc import Awaitable, Callable
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.errors import TaskFailedError
from app.services import task_service
from app.services.execution import ExecutionService
from app.services.planning_service import PlanningService

PLANNING_STOPPED_REASON = "Planning stopped on an unexpected error in the service."
EXECUTION_STOPPED_REASON = "Execution stopped on an unexpected error in the service."

logger = logging.getLogger(__name__)


class TaskWork:
    """Plans a task and then runs its plan, as one piece of work.

    One piece and not one per stage, so a task never has two things working on it and
    cancelling a task cancels one thing. This is also the one place that ends a task as
    failed: a stage raises `TaskFailedError` with the reason, and any other error of a
    stage becomes the fixed sentence of that stage.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        planning_service: PlanningService,
        execution_service: ExecutionService,
    ) -> None:
        self._session_factory = session_factory
        self._planning_service = planning_service
        self._execution_service = execution_service

    async def run(self, task_id: UUID) -> None:
        """Takes the task through its stages, or ends it as failed with the reason."""
        try:
            await _run_stage(self._planning_service.plan_task, task_id, PLANNING_STOPPED_REASON)
            await _run_stage(
                self._execution_service.execute_plan, task_id, EXECUTION_STOPPED_REASON
            )
        except TaskFailedError as failure:
            async with self._session_factory.begin() as session:
                await task_service.mark_as_failed(session, task_id, reason=str(failure))


async def _run_stage(
    run_stage: Callable[[UUID], Awaitable[None]], task_id: UUID, reason_if_it_stops: str
) -> None:
    try:
        await run_stage(task_id)
    except TaskFailedError:
        raise
    except Exception as unexpected_error:
        # The details go to the log only: they can hold what a client must not see.
        logger.exception("The work on task %s stopped on an unexpected error", task_id)
        raise TaskFailedError(reason_if_it_stops) from unexpected_error
