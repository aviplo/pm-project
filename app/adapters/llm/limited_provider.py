"""The limits every LLM call runs under, whichever provider makes the call."""

import asyncio
import logging
import time

from pydantic import BaseModel

from app.adapters.llm.call_clock import usage_of_a_call_with_no_response
from app.adapters.llm.errors import LLMTimedOutError
from app.adapters.llm.provider import LLMAnswer, LLMProvider
from app.settings import Settings

logger = logging.getLogger(__name__)


class LimitedLLMProvider:
    """Wraps a provider. Callers use it exactly as they would use the provider itself.

    The limit on simultaneous calls holds for the calls made through one instance, so the
    service builds a single instance and hands it to every caller. Build it while the
    event loop of the application is running: an asyncio semaphore cannot move between loops.
    """

    def __init__(
        self, provider: LLMProvider, max_concurrent_calls: int, call_timeout_seconds: float
    ) -> None:
        self._provider = provider
        self._call_slots = asyncio.Semaphore(max_concurrent_calls)
        self._call_timeout_seconds = call_timeout_seconds

    async def generate_answer[AnswerType: BaseModel](
        self, system_prompt: str, user_prompt: str, answer_type: type[AnswerType]
    ) -> LLMAnswer[AnswerType]:
        # The deadline starts only once the call has its slot, so time spent waiting for a
        # slot does not count against the call.
        logger.debug("An LLM call waits for a call slot")
        async with self._call_slots:
            logger.debug("The LLM call has its slot and is sent")
            llm_answer = await self._generate_before_deadline(
                system_prompt, user_prompt, answer_type
            )
        usage = llm_answer.usage
        logger.debug(
            "The LLM call was answered (input tokens %d, output tokens %d, %d ms)",
            usage.input_tokens,
            usage.output_tokens,
            usage.duration_ms,
        )
        return llm_answer

    async def aclose(self) -> None:
        await self._provider.aclose()

    async def _generate_before_deadline[AnswerType: BaseModel](
        self, system_prompt: str, user_prompt: str, answer_type: type[AnswerType]
    ) -> LLMAnswer[AnswerType]:
        deadline = asyncio.timeout(self._call_timeout_seconds)
        started_at = time.perf_counter()
        try:
            async with deadline:
                return await self._provider.generate_answer(system_prompt, user_prompt, answer_type)
        except TimeoutError as timeout_error:
            # A provider can raise a timeout of its own, such as a socket read timeout.
            # Only the passing of our deadline is reported as our cut-off.
            if not deadline.expired():
                raise
            cut_off_error = LLMTimedOutError(
                f"The LLM call was cut off after {self._call_timeout_seconds:g} seconds"
            )
            cut_off_error.usage = usage_of_a_call_with_no_response(started_at)
            logger.warning("%s", cut_off_error)
            raise cut_off_error from timeout_error


def limit_llm_calls(provider: LLMProvider, settings: Settings) -> LimitedLLMProvider:
    """Wraps the provider in the limits the settings name. Call it inside the running event loop."""
    return LimitedLLMProvider(
        provider,
        max_concurrent_calls=settings.llm_max_concurrent_calls,
        call_timeout_seconds=settings.llm_call_timeout_seconds,
    )
