"""The task use cases: store a task, read it back and change its status."""

import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid7

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.plan import PlanStep
from app.domain.task import FINAL_TASK_STATUSES, OutputFormat, TaskConstraints, TaskStatus
from app.errors import TaskAlreadyEndedError, TaskHasNoPlanError, TaskNotFoundError
from app.models.execution_plan import ExecutionPlan
from app.models.task import Task
from app.repositories import task_repository
from app.services import step_service

logger = logging.getLogger(__name__)


def submit_task(
    session: AsyncSession,
    goal: str,
    constraints: TaskConstraints,
    output_format: OutputFormat,
    deadline_seconds: int | None,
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
        deadline_at=_deadline_of(submitted_at, deadline_seconds),
    )
    task_repository.add_task(session, task)
    return task


def _deadline_of(submitted_at: datetime, deadline_seconds: int | None) -> datetime | None:
    if deadline_seconds is None:
        return None
    return submitted_at + timedelta(seconds=deadline_seconds)


async def get_task(session: AsyncSession, task_id: UUID) -> Task:
    task = await task_repository.find_task(session, task_id)
    if task is None:
        raise TaskNotFoundError(task_id)
    return task


async def mark_as_planning(session: AsyncSession, task_id: UUID) -> Task:
    return await _change_status(session, task_id, TaskStatus.PLANNING)


async def mark_as_executing(session: AsyncSession, task_id: UUID) -> Task:
    return await _change_status(session, task_id, TaskStatus.EXECUTING)


async def mark_as_completed(session: AsyncSession, task_id: UUID) -> None:
    await _change_status(session, task_id, TaskStatus.COMPLETED)


async def mark_as_cancelled(
    session: AsyncSession, task_id: UUID, reason_for_its_running_steps: str
) -> Task:
    task = await _change_status(session, task_id, TaskStatus.CANCELLED)
    await _close_the_running_steps_of(session, task, reason_for_its_running_steps)
    return task


async def mark_as_failed(
    session: AsyncSession, task_id: UUID, reason: str, *, reason_for_its_running_steps: str
) -> Task:
    task = await _change_status(session, task_id, TaskStatus.FAILED)
    task.error = reason
    await _close_the_running_steps_of(session, task, reason_for_its_running_steps)
    return task


def plan_of(task: Task) -> ExecutionPlan:
    """The plan a stage works on. Raises `TaskHasNoPlanError` when the task has none yet."""
    if task.plan is None:
        raise TaskHasNoPlanError(task.id)
    return task.plan


def plan_steps_of(plan: ExecutionPlan) -> list[PlanStep]:
    return [PlanStep.model_validate(step, from_attributes=True) for step in plan.steps]


async def _change_status(session: AsyncSession, task_id: UUID, new_status: TaskStatus) -> Task:
    """The one place that changes a task's status. Raises `TaskAlreadyEndedError` when the
    task is in a final status: whoever ended it first decided, and nothing rewrites that."""
    changed_at = datetime.now(UTC)
    finished_at = changed_at if new_status in FINAL_TASK_STATUSES else None
    task = await task_repository.change_the_status_of_a_task_that_has_not_ended(
        session, task_id, new_status, changed_at, finished_at
    )
    if task is None:
        raise await _reason_the_status_was_not_changed(session, task_id)
    logger.debug("Task %s is now %s", task_id, new_status)
    return task


async def _reason_the_status_was_not_changed(
    session: AsyncSession, task_id: UUID
) -> TaskNotFoundError | TaskAlreadyEndedError:
    status = await task_repository.find_status(session, task_id)
    if status is None:
        return TaskNotFoundError(task_id)
    return TaskAlreadyEndedError(status)


async def _close_the_running_steps_of(session: AsyncSession, task: Task, reason: str) -> None:
    # Whatever ends a task before its plan has run to the end goes through here, so a task
    # in a final status never has a step that still says `running`.
    if task.plan is None:
        return
    await step_service.close_the_running_steps(session, task.plan.id, reason)
