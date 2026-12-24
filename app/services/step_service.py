"""The step use cases: record what happens to a step as it runs."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.llm.provider import LLMAnswer, LLMCallUsage
from app.domain.agent_output import AgentAnswer
from app.domain.step import StepStatus
from app.models.execution_step import ExecutionStep
from app.repositories import execution_repository


async def mark_as_running(session: AsyncSession, plan_id: UUID, step_id: str) -> None:
    step = await execution_repository.get_step(session, plan_id, step_id)
    step.status = StepStatus.RUNNING
    step.started_at = datetime.now(UTC)


async def mark_as_completed(
    session: AsyncSession, plan_id: UUID, step_id: str, llm_answer: LLMAnswer[AgentAnswer]
) -> None:
    step = await execution_repository.get_step(session, plan_id, step_id)
    step.status = StepStatus.COMPLETED
    step.completed_at = datetime.now(UTC)
    step.output = llm_answer.answer.model_dump()
    _store_the_numbers_of_the_call(step, llm_answer.usage)


async def mark_as_failed(
    session: AsyncSession, plan_id: UUID, step_id: str, reason: str, usage: LLMCallUsage
) -> None:
    """Records the failure with what the failed call used: a rejected answer was paid for."""
    step = await execution_repository.get_step(session, plan_id, step_id)
    step.status = StepStatus.FAILED
    step.completed_at = datetime.now(UTC)
    step.error = reason
    _store_the_numbers_of_the_call(step, usage)


def _store_the_numbers_of_the_call(step: ExecutionStep, usage: LLMCallUsage) -> None:
    step.input_tokens = usage.input_tokens
    step.output_tokens = usage.output_tokens
    step.execution_time_ms = usage.duration_ms
