"""The summary use case: shorten the long outputs a step is about to receive."""

import logging
from collections.abc import Sequence
from dataclasses import replace
from uuid import UUID

from app.adapters.llm.errors import LLMProviderError
from app.domain.llm_call import LLMCallRole
from app.domain.output_summary import OutputSummary
from app.domain.step_context import StepOutput
from app.errors import OutputNotSummarizedError
from app.prompts.summary import SUMMARY_SYSTEM_PROMPT, build_summary_request
from app.services.failure_reasons import reason_for_a_failed_call
from app.services.recorded_llm_calls import RecordedLLMCalls

logger = logging.getLogger(__name__)


class SummaryService:
    """Replaces each output above the limit by a summary, written by one LLM call.

    The summary is written for the step that receives it and is stored nowhere, so an
    output that two steps depend on is summarized twice. The stored output stays whole:
    the trace and the synthesizer always read the full text.
    """

    def __init__(self, llm_calls: RecordedLLMCalls, summary_threshold_characters: int) -> None:
        self._llm_calls = llm_calls
        self._summary_threshold_characters = summary_threshold_characters

    async def shorten_the_long_outputs(
        self, task_id: UUID, outputs: Sequence[StepOutput]
    ) -> list[StepOutput]:
        """The same outputs in the same order, the long ones as summaries.

        Raises `OutputNotSummarizedError` when a summary call fails for good.
        """
        return [await self._shortened_if_long(task_id, output) for output in outputs]

    async def _shortened_if_long(self, task_id: UUID, output: StepOutput) -> StepOutput:
        if len(output.content) <= self._summary_threshold_characters:
            return output
        try:
            summary = await self._llm_calls.ask(
                task_id,
                LLMCallRole.SUMMARIZER,
                system_prompt=SUMMARY_SYSTEM_PROMPT,
                user_prompt=build_summary_request(output),
                answer_type=OutputSummary,
            )
        except LLMProviderError as last_error:
            reason = reason_for_a_failed_call(LLMCallRole.SUMMARIZER, last_error)
            raise OutputNotSummarizedError(output.step_id, reason) from last_error
        logger.info(
            "The output of step %s was summarized (characters %d to %d)",
            output.step_id,
            len(output.content),
            len(summary.content),
        )
        # The sources are passed on as they are: a summary must not lose where facts came from.
        return replace(output, content=summary.content, is_a_summary=True)
