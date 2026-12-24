"""The LLM provider backed by the Claude API.

No type or error of the Claude SDK leaves this module: answers come back as `LLMAnswer`
and every failure as one of the typed errors of `app.adapters.llm.errors`.
"""

import time

import anthropic
from anthropic.types.beta import BetaMessage
from pydantic import BaseModel, SecretStr, ValidationError

from app.adapters.llm.call_clock import milliseconds_since, usage_of_a_call_with_no_response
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
from app.adapters.llm.provider import LLMAnswer, LLMCallUsage
from app.settings import Settings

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


MISSING_API_KEY_MESSAGE = (
    "ANTHROPIC_API_KEY is not set, so no LLM call can be made. "
    "Set it in .env and restart the service."
)
HIDDEN_API_KEY = "[hidden]"


class ClaudeProvider:
    def __init__(self, api_key: SecretStr, model: str, max_output_tokens: int) -> None:
        # The SDK's own retries are off: retrying is decided in one place, the failure
        # policy of the service, where every attempt is visible.
        self._api_key = api_key.get_secret_value()
        self._client = anthropic.AsyncAnthropic(api_key=self._api_key, max_retries=0)
        self._model = model
        self._max_output_tokens = max_output_tokens

    async def aclose(self) -> None:
        await self._client.close()

    async def generate_answer[AnswerType: BaseModel](
        self, system_prompt: str, user_prompt: str, answer_type: type[AnswerType]
    ) -> LLMAnswer[AnswerType]:
        if not self._api_key:
            # Said here in plain words; the API's own answer to an empty key is less clear.
            raise LLMCallRejectedError(MISSING_API_KEY_MESSAGE)
        started_at = time.perf_counter()
        try:
            message = await self._send(system_prompt, user_prompt, answer_type)
        except LLMProviderError as provider_error:
            provider_error.usage = usage_of_a_call_with_no_response(started_at)
            raise
        return llm_answer_from(message, answer_type, milliseconds_since(started_at))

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
            raise hide_api_key(typed_error_for(sdk_error), self._api_key) from sdk_error


def build_claude_provider(settings: Settings) -> ClaudeProvider:
    return ClaudeProvider(
        api_key=settings.anthropic_api_key,
        model=settings.llm_model,
        max_output_tokens=settings.llm_max_output_tokens,
    )


def typed_error_for(sdk_error: anthropic.APIError) -> LLMProviderError:
    """Names an SDK failure by what the failure policy can do about it."""
    if isinstance(sdk_error, anthropic.APIStatusError):
        return _typed_error_for_status(sdk_error)
    if isinstance(sdk_error, anthropic.APITimeoutError):
        return LLMTimedOutError(sdk_error.message)
    # No usable HTTP answer: the connection failed, or the response could not be read.
    return LLMProviderUnavailableError(sdk_error.message)


def hide_api_key(error: LLMProviderError, api_key: str) -> LLMProviderError:
    """The same error, with the numbers of its call, and the key removed from its message.

    The message comes from the API. It ends up on a task that clients read and in the log,
    and the key must reach neither, whatever the API wrote.
    """
    error_without_the_key = type(error)(str(error).replace(api_key, HIDDEN_API_KEY))
    error_without_the_key.usage = error.usage
    return error_without_the_key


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


def llm_answer_from[AnswerType: BaseModel](
    message: BetaMessage, answer_type: type[AnswerType], duration_ms: int
) -> LLMAnswer[AnswerType]:
    """The answer with the numbers of its call. A rejected response raises with the same numbers."""
    usage = LLMCallUsage(message.usage.input_tokens, message.usage.output_tokens, duration_ms)
    try:
        answer = read_answer(message, answer_type)
    except LLMProviderError as provider_error:
        # The tokens of a rejected response were paid for all the same.
        provider_error.usage = usage
        raise
    return LLMAnswer(answer, usage)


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
