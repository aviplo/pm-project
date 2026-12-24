"""A provider that makes no LLM call: each test scripts the outcomes it plays back."""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from app.adapters.llm.errors import LLMInvalidAnswerError
from app.adapters.llm.provider import LLMAnswer


@dataclass(frozen=True)
class ScriptedAnswer:
    """What the model "wrote", as raw content, with the tokens the call is said to have used."""

    content: dict[str, Any]
    input_tokens: int
    output_tokens: int
    # What the fake reports as the duration of the call; it does not wait this long.
    duration_ms: int = 0
    # Lets a test hold a call open, to check a timeout or how many calls run at once.
    delay_seconds: float = 0


@dataclass(frozen=True)
class RecordedCall:
    system_prompt: str
    user_prompt: str


class FakeLLMProvider:
    """Plays the scripted outcomes in order, one per call, and records every call.

    An outcome is an answer to return or an error to raise. It also reports the highest
    number of calls that were running at the same moment.
    """

    def __init__(self, outcomes: Sequence[ScriptedAnswer | Exception]) -> None:
        self._remaining_outcomes = list(outcomes)
        self.calls: list[RecordedCall] = []
        self.peak_concurrent_calls = 0
        self._running_calls = 0
        self.is_closed = False

    def queue_outcomes(self, *outcomes: ScriptedAnswer | Exception) -> None:
        """Adds outcomes after the ones already scripted."""
        self._remaining_outcomes.extend(outcomes)

    async def aclose(self) -> None:
        self.is_closed = True

    async def generate_answer[AnswerType: BaseModel](
        self, system_prompt: str, user_prompt: str, answer_type: type[AnswerType]
    ) -> LLMAnswer[AnswerType]:
        self.calls.append(RecordedCall(system_prompt, user_prompt))
        outcome = self._remaining_outcomes.pop(0)
        self._running_calls += 1
        self.peak_concurrent_calls = max(self.peak_concurrent_calls, self._running_calls)
        try:
            return await self._play(outcome, answer_type)
        finally:
            self._running_calls -= 1

    async def _play[AnswerType: BaseModel](
        self, outcome: ScriptedAnswer | Exception, answer_type: type[AnswerType]
    ) -> LLMAnswer[AnswerType]:
        if isinstance(outcome, Exception):
            raise outcome
        await asyncio.sleep(outcome.delay_seconds)
        # Checked against the type the caller asked for, as every provider must do, so a
        # test can script a bad answer and see what the caller does with the error.
        try:
            answer = answer_type.model_validate(outcome.content)
        except ValidationError as validation_error:
            raise LLMInvalidAnswerError from validation_error
        return LLMAnswer(
            answer=answer,
            input_tokens=outcome.input_tokens,
            output_tokens=outcome.output_tokens,
            duration_ms=outcome.duration_ms,
        )
