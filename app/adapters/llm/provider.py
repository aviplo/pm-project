"""The LLM provider interface: the only way the service talks to a language model.

Nothing specific to one vendor crosses this interface, so the Claude provider and the fake
provider used in tests are interchangeable.
"""

from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel


@dataclass(frozen=True)
class LLMCallUsage:
    """What one LLM call used: its tokens and its time."""

    # Kept apart because the two are priced differently.
    input_tokens: int
    output_tokens: int
    # How long the call to the model took. The provider measures it, so the time a call
    # spent waiting for a free slot is never counted as the call's own.
    duration_ms: int

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


NO_LLM_CALL = LLMCallUsage(input_tokens=0, output_tokens=0, duration_ms=0)


@dataclass(frozen=True)
class LLMAnswer[AnswerType: BaseModel]:
    """An answer already validated against the type the caller asked for."""

    answer: AnswerType
    usage: LLMCallUsage


class LLMProvider(Protocol):
    async def generate_answer[AnswerType: BaseModel](
        self, system_prompt: str, user_prompt: str, answer_type: type[AnswerType]
    ) -> LLMAnswer[AnswerType]:
        """Makes one LLM call and returns the answer as an `answer_type` object."""
        ...

    async def aclose(self) -> None:
        """Releases what the provider holds open, such as its HTTP connections."""
        ...
