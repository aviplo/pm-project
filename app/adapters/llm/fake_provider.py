"""A provider that makes no LLM call: each test scripts the outcomes it plays back."""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from app.adapters.llm.errors import LLMInvalidAnswerError
from app.adapters.llm.provider import LLMAnswer, LLMCallUsage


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
    # Lets a test hold a call open until the moment it chooses: the call returns once the
    # test sets this event.
    held_until: asyncio.Event | None = None


@dataclass(frozen=True)
class RecordedCall:
    system_prompt: str
    user_prompt: str


type ScriptedOutcome = ScriptedAnswer | Exception


class FakeLLMProvider:
    """Plays the scripted outcomes in order, one per call, and records every call.

    An outcome is an answer to return or an error to raise. An outcome can also be bound
    to a text: it then answers a request that contains the text, whenever that request
    comes. This is how steps that run at the same time each get their own answer. The fake
    also reports the highest number of calls that were running at the same moment.
    """

    def __init__(self, outcomes: Sequence[ScriptedOutcome]) -> None:
        self._remaining_outcomes = list(outcomes)
        self._outcomes_by_request_text: dict[str, list[ScriptedOutcome]] = {}
        self.calls: list[RecordedCall] = []
        self.peak_concurrent_calls = 0
        self._running_calls = 0
        self.is_closed = False

    def queue_outcomes(self, *outcomes: ScriptedOutcome) -> None:
        """Adds outcomes after the ones already scripted."""
        self._remaining_outcomes.extend(outcomes)

    def queue_outcome_for_requests_containing(
        self, request_text: str, outcome: ScriptedOutcome
    ) -> None:
        """Binds the outcome to the next request whose user prompt contains the text."""
        self._outcomes_by_request_text.setdefault(request_text, []).append(outcome)

    async def aclose(self) -> None:
        self.is_closed = True

    async def generate_answer[AnswerType: BaseModel](
        self, system_prompt: str, user_prompt: str, answer_type: type[AnswerType]
    ) -> LLMAnswer[AnswerType]:
        self.calls.append(RecordedCall(system_prompt, user_prompt))
        outcome = self._next_outcome_for(user_prompt)
        self._running_calls += 1
        self.peak_concurrent_calls = max(self.peak_concurrent_calls, self._running_calls)
        try:
            return await self._play(outcome, answer_type)
        finally:
            self._running_calls -= 1

    def _next_outcome_for(self, user_prompt: str) -> ScriptedOutcome:
        for request_text, bound_outcomes in self._outcomes_by_request_text.items():
            if bound_outcomes and request_text in user_prompt:
                return bound_outcomes.pop(0)
        return self._remaining_outcomes.pop(0)

    async def _play[AnswerType: BaseModel](
        self, outcome: ScriptedOutcome, answer_type: type[AnswerType]
    ) -> LLMAnswer[AnswerType]:
        if isinstance(outcome, Exception):
            raise outcome
        await asyncio.sleep(outcome.delay_seconds)
        if outcome.held_until is not None:
            await outcome.held_until.wait()
        # Checked against the type the caller asked for, as every provider must do, so a
        # test can script a bad answer and see what the caller does with the error.
        usage = LLMCallUsage(outcome.input_tokens, outcome.output_tokens, outcome.duration_ms)
        try:
            answer = answer_type.model_validate(outcome.content)
        except ValidationError as validation_error:
            invalid_answer_error = LLMInvalidAnswerError()
            # As with a real provider: a rejected answer used its tokens and its time.
            invalid_answer_error.usage = usage
            raise invalid_answer_error from validation_error
        return LLMAnswer(answer, usage)
