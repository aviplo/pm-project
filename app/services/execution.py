"""The execution use case: run the steps of a task's stored plan."""

import logging
import time
from collections.abc import Sequence
from functools import partial
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.llm.call_clock import milliseconds_since
from app.adapters.llm.errors import LLMProviderError
from app.adapters.llm.provider import LLMCallUsage
from app.agents.registry import AgentRegistry
from app.domain.plan import PlanStep
from app.domain.step_context import StepOutput
from app.domain.task import TaskConstraints
from app.errors import TaskFailedError, TaskHasNoPlanError
from app.services import step_service, task_service
from app.services.failure_reasons import reason_for_a_failed_call
from app.services.plan_run import PlanRun, StepFailure, StepResult

STEP_STOPPED_REASON = "The step stopped on an unexpected error in the service."

logger = logging.getLogger(__name__)


class ExecutionService:
    """Runs plans in the background, so it opens its own database sessions."""

    def __init__(
        self, session_factory: async_sessionmaker[AsyncSession], agent_registry: AgentRegistry
    ) -> None:
        self._session_factory = session_factory
        self._agent_registry = agent_registry

    async def execute_plan(self, task_id: UUID) -> None:
        """Runs every step of the task's plan. Raises `TaskFailedError` when that fails."""
        failures = await self._run_the_plan(task_id)
        if failures:
            raise TaskFailedError(_reason_for(failures))

    async def _run_the_plan(self, task_id: UUID) -> list[StepFailure]:
        # Committed on its own, before the first step is called, so a client that reads the
        # task meanwhile sees that execution has started.
        async with self._session_factory.begin() as session:
            task = await task_service.mark_as_executing(session, task_id)
        if task.plan is None:
            raise TaskHasNoPlanError(task_id)
        steps = [PlanStep.model_validate(step, from_attributes=True) for step in task.plan.steps]
        constraints = TaskConstraints.model_validate(task.constraints)
        run_step = partial(self._run_step, task.plan.id, constraints)
        return await PlanRun(steps, run_step).run_to_the_end()

    async def _run_step(
        self,
        plan_id: UUID,
        constraints: TaskConstraints,
        step: PlanStep,
        dependency_outputs: Sequence[StepOutput],
    ) -> StepResult:
        """Runs one step and saves each change of it. A failed call is returned, not raised,
        so one failing step never loses what the steps beside it produce."""
        async with self._session_factory.begin() as session:
            await step_service.mark_as_running(session, plan_id, step.id)
        started_at = time.perf_counter()
        try:
            agent = self._agent_registry.find_agent(step.agent)
            llm_answer = await agent.run(step.action, step.input, constraints, dependency_outputs)
        except LLMProviderError as provider_error:
            reason = reason_for_a_failed_call("agent", provider_error)
            return await self._record_failure(plan_id, step.id, reason, provider_error.usage)
        except Exception:
            # The details go to the log only: they can hold what a client must not see.
            logger.exception("Step %s of plan %s stopped on an unexpected error", step.id, plan_id)
            usage = _usage_of_a_step_that_stopped(started_at)
            return await self._record_failure(plan_id, step.id, STEP_STOPPED_REASON, usage)
        async with self._session_factory.begin() as session:
            await step_service.mark_as_completed(session, plan_id, step.id, llm_answer)
        return StepOutput(step.id, step.agent, llm_answer.answer.content, llm_answer.answer.sources)

    async def _record_failure(
        self, plan_id: UUID, step_id: str, reason: str, usage: LLMCallUsage
    ) -> StepFailure:
        async with self._session_factory.begin() as session:
            await step_service.mark_as_failed(session, plan_id, step_id, reason, usage)
        return StepFailure(step_id, reason)


def _usage_of_a_step_that_stopped(started_at: float) -> LLMCallUsage:
    # An unexpected error carries no numbers of a call, so the service measures the step
    # itself. Unlike the time of a call, this includes any wait for a free call slot.
    return LLMCallUsage(input_tokens=0, output_tokens=0, duration_ms=milliseconds_since(started_at))


def _reason_for(failures: Sequence[StepFailure]) -> str:
    return " ".join(f"Step '{failure.step_id}' failed. {failure.reason}" for failure in failures)
