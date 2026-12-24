"""The step use cases: record what happens to a step as it runs."""

from collections.abc import Collection
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.agent_output import AgentAnswer
from app.domain.step import StepStatus
from app.models.execution_step import ExecutionStep
from app.repositories import execution_repository
from app.services.step_calls import StepCalls


async def mark_as_running(session: AsyncSession, plan_id: UUID, step_id: str) -> None:
    step = await execution_repository.get_step(session, plan_id, step_id)
    step.status = StepStatus.RUNNING
    step.started_at = datetime.now(UTC)


async def mark_as_completed(
    session: AsyncSession, plan_id: UUID, step_id: str, answer: AgentAnswer, calls: StepCalls
) -> None:
    step = await execution_repository.get_step(session, plan_id, step_id)
    step.status = StepStatus.COMPLETED
    step.completed_at = datetime.now(UTC)
    step.output = answer.model_dump()
    _store_the_numbers_of_the_calls(step, calls)


async def mark_as_failed(
    session: AsyncSession, plan_id: UUID, step_id: str, reason: str, calls: StepCalls
) -> None:
    """Records the failure with what its calls used: a rejected answer was paid for."""
    step = await execution_repository.get_step(session, plan_id, step_id)
    step.status = StepStatus.FAILED
    step.completed_at = datetime.now(UTC)
    step.error = reason
    _store_the_numbers_of_the_calls(step, calls)


async def mark_as_skipped(
    session: AsyncSession, plan_id: UUID, step_ids: Collection[str], failed_step_id: str
) -> None:
    """Records that those steps will never run, because a step they are built on failed.

    A step already skipped for an earlier failure keeps that failure as its reason.
    """
    reason = f"Skipped because step '{failed_step_id}' failed."
    await execution_repository.skip_the_pending_steps(
        session, plan_id, step_ids, skipped_at=datetime.now(UTC), reason=reason
    )


async def close_the_running_steps(session: AsyncSession, plan_id: UUID, reason: str) -> None:
    """Ends every step of the plan that nothing works on any more as `cancelled`.

    Whoever stops the work on a plan calls this, with its own reason, so that a task in a
    final status never has a step that still says `running`.
    """
    await execution_repository.cancel_the_running_steps(
        session, plan_id, cancelled_at=datetime.now(UTC), reason=reason
    )


async def store_the_calls_made_so_far(
    session: AsyncSession, plan_id: UUID, step_id: str, calls: StepCalls
) -> None:
    """Saves what the calls that have returned used, while the step is still running.

    A step that is cut later keeps these numbers: the work writes nothing when it is cut.
    """
    step = await execution_repository.get_step(session, plan_id, step_id)
    _store_the_numbers_of_the_calls(step, calls)


def _store_the_numbers_of_the_calls(step: ExecutionStep, calls: StepCalls) -> None:
    usage = calls.usage
    step.attempts = calls.attempts
    step.input_tokens = usage.input_tokens
    step.output_tokens = usage.output_tokens
    step.execution_time_ms = usage.duration_ms
