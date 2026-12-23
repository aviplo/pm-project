"""The LLM provider backed by the Claude API.

No type or error of the Claude SDK leaves this module: answers come back as `LLMAnswer`
and every failure as one of the typed errors of `app.adapters.llm.errors`.
"""

import time

import anthropic
from anthropic.types.beta import BetaMessage
from pydantic import BaseModel, SecretStr, ValidationError

from app.adapters.llm.errors import (
    LLMCallRejectedError,
    LLMInvalidAnswerError,
    LLMOutputCutOffError,
    LLMOverloadedError,
    LLMProviderError,
    LLMProviderUnavailableError,
    LLMRateLimitedError,
    LLMRefusedError,
    LLMTimedOutError,
)
from app.adapters.llm.provider import LLMAnswer

# Lets the API re-run a request that the model declined on another Claude model, inside the
# same call. It is a beta feature, so the request has to name it.
REFUSAL_FALLBACK_BETA = "server-side-fallback-2026-07-01"
FIRST_SERVER_ERROR_STATUS = 500
# Set by the API when it knows that sending the same request again cannot succeed.
SHOULD_RETRY_HEADER = "x-should-retry"
SPENDING_LIMIT_ERRORS = (
    anthropic.EnforcedSpendLimitReachedError,
    anthropic.ContractSpendLimitReachedError,
    anthropic.LinkedOrganizationSpendLimitReachedError,
)
# Statuses with a meaning of their own. Any other server error (5xx) is "unavailable" and
# any other client error (4xx) is a rejected call.
TYPED_ERROR_BY_STATUS: dict[int, type[LLMProviderError]] = {
    408: LLMTimedOutError,
    # A lock timeout on the provider's side, which clears by itself.
    409: LLMProviderUnavailableError,
    429: LLMRateLimitedError,
    529: LLMOverloadedError,
}
# The answer stopped because it ran out of room: the output limit or the context window.
CUT_OFF_STOP_REASONS = ("max_tokens", "model_context_window_exceeded")
MILLISECONDS_PER_SECOND = 1000


class ClaudeProvider:
    def __init__(self, api_key: SecretStr, model: str, max_output_tokens: int) -> None:
        # The SDK's own retries are off: retrying is decided in one place, the failure
        # policy of the service, where every attempt is visible.
        self._client = anthropic.AsyncAnthropic(api_key=api_key.get_secret_value(), max_retries=0)
        self._model = model
        self._max_output_tokens = max_output_tokens

    async def generate_answer[AnswerType: BaseModel](
        self, system_prompt: str, user_prompt: str, answer_type: type[AnswerType]
    ) -> LLMAnswer[AnswerType]:
        started_at = time.perf_counter()
        message = await self._send(system_prompt, user_prompt, answer_type)
        elapsed_seconds = time.perf_counter() - started_at
        return LLMAnswer(
            answer=read_answer(message, answer_type),
            input_tokens=message.usage.input_tokens,
            output_tokens=message.usage.output_tokens,
            duration_ms=round(elapsed_seconds * MILLISECONDS_PER_SECOND),
        )

    async def _send(
        self, system_prompt: str, user_prompt: str, answer_type: type[BaseModel]
    ) -> BetaMessage:
        try:
            return await self._client.beta.messages.create(
                model=self._model,
                max_tokens=self._max_output_tokens,
                system=system_prompt,
                messages=[{"role": "user", "content": user_prompt}],
                # Native structured output: the model can only write JSON of this shape.
                output_config={
                    "format": {
                        "type": "json_schema",
                        "schema": anthropic.transform_schema(answer_type),
                    }
                },
                betas=[REFUSAL_FALLBACK_BETA],
                fallbacks="default",
            )
        except anthropic.APIError as sdk_error:
            raise typed_error_for(sdk_error) from sdk_error


def typed_error_for(sdk_error: anthropic.APIError) -> LLMProviderError:
    """Names an SDK failure by what the failure policy can do about it."""
    if isinstance(sdk_error, anthropic.APIStatusError):
        return _typed_error_for_status(sdk_error)
    if isinstance(sdk_error, anthropic.APITimeoutError):
        return LLMTimedOutError(sdk_error.message)
    # No usable HTTP answer: the connection failed, or the response could not be read.
    return LLMProviderUnavailableError(sdk_error.message)


def _typed_error_for_status(status_error: anthropic.APIStatusError) -> LLMProviderError:
    if _will_not_succeed_if_sent_again(status_error):
        return LLMCallRejectedError(status_error.message)
    status_code = status_error.status_code
    if status_code in TYPED_ERROR_BY_STATUS:
        return TYPED_ERROR_BY_STATUS[status_code](status_error.message)
    if status_code >= FIRST_SERVER_ERROR_STATUS:
        return LLMProviderUnavailableError(status_error.message)
    return LLMCallRejectedError(status_error.message)


def _will_not_succeed_if_sent_again(status_error: anthropic.APIStatusError) -> bool:
    # A spending limit arrives with the status of a rate limit, but waiting does not lift it.
    if isinstance(status_error, SPENDING_LIMIT_ERRORS):
        return True
    return status_error.response.headers.get(SHOULD_RETRY_HEADER) == "false"


def read_answer[AnswerType: BaseModel](
    message: BetaMessage, answer_type: type[AnswerType]
) -> AnswerType:
    """Returns the answer the model wrote, or raises the typed error for why there is none."""
    # The stop reason is checked before the text is parsed: an unfinished answer holds no
    # complete JSON, and would otherwise be reported as an invalid answer.
    if message.stop_reason == "refusal":
        raise LLMRefusedError
    if message.stop_reason in CUT_OFF_STOP_REASONS:
        raise LLMOutputCutOffError
    if message.stop_reason == "server_timeout":
        raise LLMTimedOutError("The provider stopped the answer because it took too long")
    try:
        return answer_type.model_validate_json(_final_answer_text(message))
    except ValidationError as validation_error:
        raise LLMInvalidAnswerError from validation_error


def _final_answer_text(message: BetaMessage) -> str:
    """The text of the model that answered last.

    When a model declines part-way and a fallback model takes over, the response holds the
    unfinished text of the first model, a fallback marker, and then the full answer.
    """
    answer_text = ""
    for block in message.content:
        if block.type == "fallback":
            answer_text = ""
        if block.type == "text":
            answer_text += block.text
    return answer_text
