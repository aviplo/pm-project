"""The background work of one task, from its submission to its end."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.errors import TaskAlreadyEndedError, TaskFailedError
from app.infra.logging import task_in_the_log
from app.services import task_service
from app.services.execution import ExecutionService
from app.services.planning_service import PlanningService
from app.services.synthesis_service import SynthesisService

PLANNING_STOPPED_REASON = "Planning stopped on an unexpected error in the service."
EXECUTION_STOPPED_REASON = "Execution stopped on an unexpected error in the service."
SYNTHESIS_STOPPED_REASON = "Synthesis stopped on an unexpected error in the service."
WORK_STOPPED_REASON = "The work on the task stopped on an unexpected error in the service."
TASK_OUT_OF_TIME_REASON = "The task did not finish before its deadline."
STEP_OUT_OF_TIME_REASON = "The task ran out of time before this step finished."

logger = logging.getLogger(__name__)


class TaskWork:
    """Plans a task, runs its plan and writes its result, as one piece of work.

    One piece and not one per stage, so a task never has two things working on it and
    cancelling a task cancels one thing. This is also the one place that ends a task as
    failed while it is being worked on: a stage raises `TaskFailedError` with the reason,
    any other error of a stage becomes the fixed sentence of that stage, and a task whose
    deadline passes ends with the sentence of the deadline.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        planning_service: PlanningService,
        execution_service: ExecutionService,
        synthesis_service: SynthesisService,
    ) -> None:
        self._session_factory = session_factory
        self._planning_service = planning_service
        self._execution_service = execution_service
        self._synthesis_service = synthesis_service

    async def run(self, task_id: UUID) -> None:
        """Takes the task through its stages, or ends it as failed with the reason.

        Writes nothing when it is cancelled: whoever cancelled it records what became of
        the task.
        """
        with task_in_the_log(task_id):
            await self._run_unless_the_task_has_ended(task_id)

    async def _run_unless_the_task_has_ended(self, task_id: UUID) -> None:
        try:
            await self._run_or_end_as_failed(task_id)
        except TaskAlreadyEndedError:
            # The task reached a final status before this write: a cancel ended it, or
            # this work ended it a moment before its deadline passed. Nothing is wrong.
            logger.info("The work on task %s stopped: the task has already ended", task_id)

    async def _run_or_end_as_failed(self, task_id: UUID) -> None:
        try:
            await self._run_the_stages_before_the_deadline(task_id)
        except TaskFailedError as failure:
            # Steps are left running only when the run itself stopped; they get the
            # task's reason.
            reason = str(failure)
            await self._end_as_failed(task_id, reason, reason_for_its_running_steps=reason)

    async def _run_the_stages_before_the_deadline(self, task_id: UUID) -> None:
        # The limit covers everything the stages do: the calls, the waits for a call slot
        # and the waits between attempts. When it passes, whatever is running is cut the
        # way a cancel cuts it, and this work, not the cancel, records what became of the
        # task.
        seconds_until_the_deadline = await _run_stage(
            self._seconds_until_the_deadline, task_id, WORK_STOPPED_REASON
        )
        time_limit = asyncio.timeout(seconds_until_the_deadline)
        try:
            async with time_limit:
                await self._run_the_stages(task_id)
        except TimeoutError:
            # A timeout that is not this limit's own is an error like any other.
            if not time_limit.expired():
                raise
            await self._end_as_failed(
                task_id,
                TASK_OUT_OF_TIME_REASON,
                reason_for_its_running_steps=STEP_OUT_OF_TIME_REASON,
            )

    async def _seconds_until_the_deadline(self, task_id: UUID) -> float | None:
        """None for a task without a deadline. Not above zero when the deadline has passed
        already: the task then fails before its first call."""
        async with self._session_factory() as session:
            task = await task_service.get_task(session, task_id)
        if task.deadline_at is None:
            return None
        return (task.deadline_at - datetime.now(UTC)).total_seconds()

    async def _run_the_stages(self, task_id: UUID) -> None:
        await _run_stage(self._planning_service.plan_task, task_id, PLANNING_STOPPED_REASON)
        await _run_stage(self._execution_service.execute_plan, task_id, EXECUTION_STOPPED_REASON)
        await _run_stage(
            self._synthesis_service.synthesize_result, task_id, SYNTHESIS_STOPPED_REASON
        )

    async def _end_as_failed(
        self, task_id: UUID, reason: str, *, reason_for_its_running_steps: str
    ) -> None:
        # One commit, so a failed task never shows a step that still says `running`.
        async with self._session_factory.begin() as session:
            await task_service.mark_as_failed(
                session, task_id, reason, reason_for_its_running_steps=reason_for_its_running_steps
            )
        logger.warning("The task failed: %s", reason)


async def _run_stage[Result](
    run_stage: Callable[[UUID], Awaitable[Result]], task_id: UUID, reason_if_it_stops: str
) -> Result:
    try:
        return await run_stage(task_id)
    except TaskFailedError, TaskAlreadyEndedError:
        raise
    except Exception as unexpected_error:
        # The details go to the log only: they can hold what a client must not see.
        logger.exception("The work on task %s stopped on an unexpected error", task_id)
        raise TaskFailedError(reason_if_it_stops) from unexpected_error
