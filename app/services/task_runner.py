"""Owns the background work of every task: which asyncio task is working on which task."""

import asyncio
import logging
from uuid import UUID

from app.errors import TaskAlreadyRunningError
from app.services.planning_service import PlanningService

logger = logging.getLogger(__name__)


class TaskRunner:
    def __init__(self, planning_service: PlanningService) -> None:
        self._planning_service = planning_service
        self._running_work: dict[UUID, asyncio.Task[None]] = {}

    def start_planning(self, task_id: UUID) -> None:
        """Starts planning the task and returns at once. Call it on the event loop."""
        if task_id in self._running_work:
            raise TaskAlreadyRunningError(task_id)
        work = asyncio.create_task(self._planning_service.plan_task(task_id))
        self._running_work[task_id] = work
        work.add_done_callback(lambda finished_work: self._finish(task_id, finished_work))

    async def wait_until_idle(self) -> None:
        """Returns when no task has background work running."""
        while self._running_work:
            await asyncio.wait(self._running_work.values())

    async def stop(self) -> None:
        """Cancels all background work, for when the application shuts down."""
        for work in self._running_work.values():
            work.cancel()
        await self.wait_until_idle()

    def _finish(self, task_id: UUID, finished_work: asyncio.Task[None]) -> None:
        del self._running_work[task_id]
        _log_failure(task_id, finished_work)


def _log_failure(task_id: UUID, finished_work: asyncio.Task[None]) -> None:
    if finished_work.cancelled():
        return
    failure = finished_work.exception()
    if failure is not None:
        logger.error("The background work of task %s failed", task_id, exc_info=failure)
