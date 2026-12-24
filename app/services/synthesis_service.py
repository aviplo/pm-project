"""The synthesis use case: turn the outputs of a task's final steps into its stored result."""

import logging
from collections.abc import Collection
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.agent_output import AgentAnswer
from app.domain.llm_call import LLMCallRole
from app.domain.plan import PlanStep
from app.domain.step import StepStatus
from app.domain.step_context import StepOutput
from app.domain.synthesis import (
    SynthesizerAnswer,
    final_steps,
    provenance_with_the_facts_of_the_plan,
    step_ids_the_synthesizer_was_not_given,
)
from app.domain.task import TaskConstraints
from app.domain.word_count import count_words
from app.errors import TaskFailedError
from app.infra.traced import traced
from app.models.execution_plan import ExecutionPlan
from app.models.execution_step import ExecutionStep
from app.models.task import Task
from app.models.task_result import TaskResult
from app.prompts.synthesizer import (
    SYNTHESIZER_SYSTEM_PROMPT,
    build_result_repair_request,
    build_synthesizer_request,
)
from app.repositories import task_result_repository
from app.services import task_service
from app.services.recorded_llm_calls import RecordedLLMCalls

# How often a result above the word limit goes back to the synthesizer.
WORD_LIMIT_REPAIRS = 2

logger = logging.getLogger(__name__)


class SynthesisService:
    """Writes results in the background, so it opens its own database sessions."""

    def __init__(
        self, session_factory: async_sessionmaker[AsyncSession], llm_calls: RecordedLLMCalls
    ) -> None:
        self._session_factory = session_factory
        self._llm_calls = llm_calls

    @traced("Synthesis")
    async def synthesize_result(self, task_id: UUID) -> None:
        """Stores the result and completes the task. Raises `TaskFailedError` when it cannot."""
        async with self._session_factory.begin() as session:
            task = await task_service.get_task(session, task_id)
        plan = task_service.plan_of(task)
        steps = task_service.plan_steps_of(plan)
        final_outputs = _outputs_of_the_completed_final_steps(plan)
        # A final step that failed or was skipped has no output: the result is written
        # without it, and the synthesizer is told which steps those are.
        ids_with_an_output = {output.step_id for output in final_outputs}
        missing_final_steps = [
            step for step in final_steps(steps) if step.id not in ids_with_an_output
        ]
        answer = await self._write_within_the_word_limit(task, final_outputs, missing_final_steps)
        result = TaskResult(
            task_id=task_id,
            content=answer.content,
            provenance=[
                entry.model_dump()
                for entry in provenance_with_the_facts_of_the_plan(answer.provenance, steps)
            ],
            conflicts=[conflict.model_dump() for conflict in answer.conflicts],
            word_count=count_words(answer.content),
        )
        # One commit, so a task is never completed without its result.
        async with self._session_factory.begin() as session:
            task_result_repository.add_result(session, result)
            await task_service.mark_as_completed(session, task_id)
        logger.info("Task completed (result words %d)", result.word_count)

    async def _write_within_the_word_limit(
        self, task: Task, final_outputs: list[StepOutput], missing_final_steps: list[PlanStep]
    ) -> SynthesizerAnswer:
        """Asks the synthesizer, and asks again while the text is above the word limit.

        After the last repair, or after a repair that failed on its last attempt, the last
        valid text is returned as it is: the steps it is written from succeeded, and a result
        a few words too long is worth more than none. Only a failure of the first call fails
        the task.
        """
        constraints = TaskConstraints.model_validate(task.constraints)
        given_step_ids = [output.step_id for output in final_outputs]
        synthesizer_request = build_synthesizer_request(
            task.goal, constraints, task.output_format, final_outputs, missing_final_steps
        )
        answer = await self._ask_the_synthesizer(task.id, synthesizer_request, given_step_ids)
        if constraints.max_words is None:
            return answer
        for _repair in range(WORD_LIMIT_REPAIRS):
            word_count = count_words(answer.content)
            if word_count <= constraints.max_words:
                break
            logger.warning(
                "The result has %d words and the limit is %d: a shorter one is asked for",
                word_count,
                constraints.max_words,
            )
            repair_request = build_result_repair_request(
                synthesizer_request, answer.content, word_count, constraints.max_words
            )
            try:
                answer = await self._ask_the_synthesizer(task.id, repair_request, given_step_ids)
            except TaskFailedError as failed_repair:
                # The answer in hand is valid apart from its length, and it is paid for.
                logger.warning(
                    "A repair of the result of task %s failed, so the result stays above "
                    "the word limit: %s",
                    task.id,
                    failed_repair,
                )
                break
        return answer

    async def _ask_the_synthesizer(
        self, task_id: UUID, request: str, given_step_ids: Collection[str]
    ) -> SynthesizerAnswer:
        answer = await self._llm_calls.ask_or_fail_the_task(
            task_id,
            role=LLMCallRole.SYNTHESIZER,
            system_prompt=SYNTHESIZER_SYSTEM_PROMPT,
            user_prompt=request,
            answer_type=SynthesizerAnswer,
        )
        not_given = step_ids_the_synthesizer_was_not_given(answer, given_step_ids)
        if not_given:
            raise TaskFailedError(
                "The synthesizer named steps whose outputs it was not given: "
                f"{', '.join(not_given)}."
            )
        return answer


def _outputs_of_the_completed_final_steps(plan: ExecutionPlan) -> list[StepOutput]:
    final_step_ids = {step.id for step in final_steps(task_service.plan_steps_of(plan))}
    return [
        _output_of(step)
        for step in plan.steps
        if step.id in final_step_ids and step.status is StepStatus.COMPLETED
    ]


def _output_of(step: ExecutionStep) -> StepOutput:
    # Called for completed steps only, and a completed step has an output.
    answer = AgentAnswer.model_validate(step.output)
    return StepOutput(step.id, step.agent, answer.content, answer.sources)
