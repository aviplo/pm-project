"""The execution use case: run the steps of a task's stored plan."""

import logging
from collections.abc import Sequence
from functools import partial
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.llm.errors import LLMProviderError
from app.adapters.llm.provider import LLMAnswer
from app.agents.registry import AgentRegistry
from app.domain.agent_output import AgentAnswer
from app.domain.failure_policy import (
    a_result_can_be_written,
    steps_to_skip_after_the_failure_of,
)
from app.domain.plan import PlanStep
from app.domain.step_context import StepOutput
from app.domain.task import TaskConstraints
from app.errors import OutputNotSummarizedError, TaskFailedError
from app.infra.traced import traced
from app.services import step_service, task_service
from app.services.failure_reasons import reason_for_a_failed_call
from app.services.plan_run import PlanRun, StepFailure, StepResult
from app.services.retried_calls import RetriedCalls
from app.services.step_calls import StepCalls
from app.services.summary_service import SummaryService

STEP_STOPPED_REASON = "The step stopped on an unexpected error in the service."
STEP_NOT_SAVED_REASON = "The step's output could not be saved."

logger = logging.getLogger(__name__)


class ExecutionService:
    """Runs plans in the background, so it opens its own database sessions."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        agent_registry: AgentRegistry,
        retried_calls: RetriedCalls,
        summary_service: SummaryService,
    ) -> None:
        self._session_factory = session_factory
        self._agent_registry = agent_registry
        self._retried_calls = retried_calls
        self._summary_service = summary_service

    @traced("Execution")
    async def execute_plan(self, task_id: UUID) -> None:
        """Runs the steps of the task's plan.

        A failed step alone does not fail the task. Raises `TaskFailedError` only when no
        final step completed, so that there is nothing to write a result from.
        """
        # Committed on its own, before the first step is called, so a client that reads the
        # task meanwhile sees that execution has started.
        async with self._session_factory.begin() as session:
            task = await task_service.mark_as_executing(session, task_id)
        plan = task_service.plan_of(task)
        steps = task_service.plan_steps_of(plan)
        constraints = TaskConstraints.model_validate(task.constraints)
        run_step = partial(self._run_step, task_id, plan.id, steps, constraints)
        outcome = await PlanRun(steps, run_step).run_to_the_end()
        logger.info(
            "Steps ended (total %d, completed %d, failed %d)",
            len(steps),
            len(outcome.completed_step_ids),
            len(outcome.failures),
        )
        if not a_result_can_be_written(steps, outcome.completed_step_ids):
            raise TaskFailedError(_reason_for(outcome.failures))

    async def _run_step(
        self,
        task_id: UUID,
        plan_id: UUID,
        steps_of_the_plan: Sequence[PlanStep],
        constraints: TaskConstraints,
        step: PlanStep,
        dependency_outputs: Sequence[StepOutput],
    ) -> StepResult:
        """Runs one step and saves each change of it. A failed step is returned, not raised,
        so one failing step never loses what the steps beside it produce. It raises only
        when the failure itself cannot be recorded; that stops the run."""
        await self._mark_as_running(plan_id, step)
        calls = StepCalls()
        try:
            # Shortened here, inside the step that receives them, so a summary that cannot
            # be written fails this step alone and the run goes on as after any failed step.
            outputs_to_pass_on = await self._summary_service.shorten_the_long_outputs(
                task_id, dependency_outputs
            )
            answer = await self._ask_the_agent(
                plan_id, step, constraints, outputs_to_pass_on, calls
            )
        except (LLMProviderError, OutputNotSummarizedError) as failure:
            reason = _reason_for_a_failed_step(failure)
            return await self._record_failure(plan_id, steps_of_the_plan, step.id, reason, calls)
        except Exception:
            # The details go to the log only: they can hold what a client must not see.
            logger.exception("Step %s of plan %s stopped on an unexpected error", step.id, plan_id)
            calls.add_the_time_of_the_call_that_stopped()
            return await self._record_failure(
                plan_id, steps_of_the_plan, step.id, STEP_STOPPED_REASON, calls
            )
        return await self._save_the_output(plan_id, steps_of_the_plan, step, answer, calls)

    async def _mark_as_running(self, plan_id: UUID, step: PlanStep) -> None:
        async with self._session_factory.begin() as session:
            await step_service.mark_as_running(session, plan_id, step.id)
        logger.info("Step %s started (agent %s, action %s)", step.id, step.agent, step.action)

    async def _save_the_output(
        self,
        plan_id: UUID,
        steps_of_the_plan: Sequence[PlanStep],
        step: PlanStep,
        answer: AgentAnswer,
        calls: StepCalls,
    ) -> StepResult:
        try:
            async with self._session_factory.begin() as session:
                await step_service.mark_as_completed(session, plan_id, step.id, answer, calls)
        except Exception:
            # The database refused the output. Only this step fails; the details can hold
            # the output itself, so they go to the log only.
            logger.exception("The output of step %s of plan %s was not saved", step.id, plan_id)
            return await self._record_failure(
                plan_id, steps_of_the_plan, step.id, STEP_NOT_SAVED_REASON, calls
            )
        usage = calls.usage
        logger.info(
            "Step %s completed (attempts %d, input tokens %d, output tokens %d, %d ms)",
            step.id,
            calls.attempts,
            usage.input_tokens,
            usage.output_tokens,
            usage.duration_ms,
        )
        return StepOutput(step.id, step.agent, answer.content, answer.sources)

    async def _ask_the_agent(
        self,
        plan_id: UUID,
        step: PlanStep,
        constraints: TaskConstraints,
        dependency_outputs: Sequence[StepOutput],
        calls: StepCalls,
    ) -> AgentAnswer:
        """Calls the agent of the step, again after a failure the policy retries. Every
        call is counted in `calls`, the failed ones included."""
        agent = self._agent_registry.find_agent(step.agent)

        async def call_the_agent() -> LLMAnswer[AgentAnswer]:
            calls.start_a_call()
            return await agent.run(step.action, step.input, constraints, dependency_outputs)

        async def record_what_the_failed_attempt_used(provider_error: LLMProviderError) -> None:
            calls.add(provider_error.usage)
            # Saved now and not only at the end: a step that is cancelled during a later
            # attempt keeps what its earlier attempts used.
            async with self._session_factory.begin() as session:
                await step_service.store_the_calls_made_so_far(session, plan_id, step.id, calls)

        llm_answer = await self._retried_calls.make(
            call_the_agent, record_what_the_failed_attempt_used
        )
        calls.add(llm_answer.usage)
        return llm_answer.answer

    async def _record_failure(
        self,
        plan_id: UUID,
        steps_of_the_plan: Sequence[PlanStep],
        step_id: str,
        reason: str,
        calls: StepCalls,
    ) -> StepFailure:
        ids_to_skip = [
            step.id for step in steps_to_skip_after_the_failure_of(step_id, steps_of_the_plan)
        ]
        # One commit, so a client never sees the failure without the steps it rules out.
        async with self._session_factory.begin() as session:
            await step_service.mark_as_failed(session, plan_id, step_id, reason, calls)
            await step_service.mark_as_skipped(session, plan_id, ids_to_skip, step_id)
        logger.warning("Step %s failed (attempts %d): %s", step_id, calls.attempts, reason)
        if ids_to_skip:
            logger.warning(
                "Steps %s will not run, because step %s failed", ", ".join(ids_to_skip), step_id
            )
        return StepFailure(step_id, reason)


def _reason_for_a_failed_step(failure: LLMProviderError | OutputNotSummarizedError) -> str:
    if isinstance(failure, OutputNotSummarizedError):
        return str(failure)
    return reason_for_a_failed_call("agent", failure)


def _reason_for(failures: Sequence[StepFailure]) -> str:
    return " ".join(f"Step '{failure.step_id}' failed. {failure.reason}" for failure in failures)
