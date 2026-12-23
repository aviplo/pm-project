"""A provider that makes no LLM call: each test scripts the outcomes it plays back."""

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


@dataclass(frozen=True)
class RecordedCall:
    system_prompt: str
    user_prompt: str


class FakeLLMProvider:
    """Plays the scripted outcomes in order, one per call, and records every call.

    An outcome is an answer to return or an error to raise.
    """

    def __init__(self, outcomes: Sequence[ScriptedAnswer | Exception]) -> None:
        self._remaining_outcomes = list(outcomes)
        self.calls: list[RecordedCall] = []

    async def generate_answer[AnswerType: BaseModel](
        self, system_prompt: str, user_prompt: str, answer_type: type[AnswerType]
    ) -> LLMAnswer[AnswerType]:
        self.calls.append(RecordedCall(system_prompt, user_prompt))
        outcome = self._remaining_outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        # Checked against the type the caller asked for, as every provider must do, so a
        # test can script a bad answer and see what the caller does with the error.
        try:
            answer = answer_type.model_validate(outcome.content)
        except ValidationError as validation_error:
            raise LLMInvalidAnswerError from validation_error
        return LLMAnswer(answer, outcome.input_tokens, outcome.output_tokens)
