"""How the Claude provider reads a response and names a failure.

Responses and errors are built here as the SDK builds them; nothing calls the API.
"""

from typing import Any

import anthropic
import httpx2
import pytest
from anthropic.types.beta import BetaMessage
from pydantic import SecretStr

from app.adapters.llm.claude_provider import (
    ClaudeProvider,
    hide_api_key,
    llm_answer_from,
    read_answer,
    typed_error_for,
)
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
from app.adapters.llm.provider import LLMCallUsage
from app.domain.agent_output import AgentAnswer

API_REQUEST = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
VALID_ANSWER_TEXT = '{"content": "Hi.", "sources": [], "confidence": 0.5}'
UNFINISHED_ANSWER_TEXT = '{"content": "Hi'
FALLBACK_BLOCK = {
    "type": "fallback",
    "from": {"model": "claude-opus-5-5"},
    "to": {"model": "claude-opus-4-8"},
    "trigger": {"type": "refusal", "category": None},
}


def response_message(
    stop_reason: str, content: list[dict[str, Any]], input_tokens: int = 1, output_tokens: int = 1
) -> BetaMessage:
    return BetaMessage.model_validate(
        {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": "claude-opus-5-5",
            "content": content,
            "stop_reason": stop_reason,
            "usage": {"input_tokens": input_tokens, "output_tokens": output_tokens},
        }
    )


def text_block(text: str) -> dict[str, Any]:
    return {"type": "text", "text": text}


def status_error(
    status_code: int,
    headers: dict[str, str] | None = None,
    error_class: type[anthropic.APIStatusError] = anthropic.APIStatusError,
) -> anthropic.APIStatusError:
    """An error of the SDK for an HTTP error response, built from its public classes."""
    response = httpx2.Response(status_code, headers=headers, request=API_REQUEST)
    return error_class(f"status {status_code}", response=response, body=None)


def test_a_finished_answer_is_returned_as_the_type_that_was_asked_for() -> None:
    message = response_message("end_turn", [text_block(VALID_ANSWER_TEXT)])

    answer = read_answer(message, AgentAnswer)

    assert answer == AgentAnswer(content="Hi.", sources=[], confidence=0.5)


def test_the_reasoning_of_the_model_is_not_read_as_part_of_the_answer() -> None:
    reasoning_block = {"type": "thinking", "thinking": "Let me think.", "signature": "sig"}
    message = response_message("end_turn", [reasoning_block, text_block(VALID_ANSWER_TEXT)])

    answer = read_answer(message, AgentAnswer)

    assert answer.content == "Hi."


def test_after_a_fallback_only_the_answer_of_the_fallback_model_is_read() -> None:
    message = response_message(
        "end_turn",
        [text_block(UNFINISHED_ANSWER_TEXT), FALLBACK_BLOCK, text_block(VALID_ANSWER_TEXT)],
    )

    answer = read_answer(message, AgentAnswer)

    assert answer.content == "Hi."


@pytest.mark.parametrize(
    ("stop_reason", "expected_error"),
    [
        ("refusal", LLMRefusedError),
        ("max_tokens", LLMOutputCutOffError),
        ("model_context_window_exceeded", LLMOutputCutOffError),
        ("server_timeout", LLMTimedOutError),
        ("end_turn", LLMInvalidAnswerError),
    ],
)
def test_an_unfinished_answer_is_named_by_the_reason_the_model_stopped(
    stop_reason: str, expected_error: type[LLMProviderError]
) -> None:
    message = response_message(stop_reason, [text_block(UNFINISHED_ANSWER_TEXT)])

    with pytest.raises(expected_error):
        read_answer(message, AgentAnswer)


def test_a_finished_answer_comes_with_the_tokens_and_the_time_of_its_call() -> None:
    message = response_message(
        "end_turn", [text_block(VALID_ANSWER_TEXT)], input_tokens=900, output_tokens=40
    )

    llm_answer = llm_answer_from(message, AgentAnswer, duration_ms=1200)

    assert llm_answer.answer.content == "Hi."
    assert llm_answer.usage == LLMCallUsage(input_tokens=900, output_tokens=40, duration_ms=1200)
    assert llm_answer.usage.total_tokens == 940


@pytest.mark.parametrize("stop_reason", ["refusal", "max_tokens", "end_turn"])
def test_a_rejected_response_keeps_the_tokens_and_the_time_of_its_call(stop_reason: str) -> None:
    message = response_message(
        stop_reason, [text_block(UNFINISHED_ANSWER_TEXT)], input_tokens=900, output_tokens=40
    )

    with pytest.raises(LLMProviderError) as rejection:
        llm_answer_from(message, AgentAnswer, duration_ms=1200)

    assert rejection.value.usage == LLMCallUsage(
        input_tokens=900, output_tokens=40, duration_ms=1200
    )


def test_a_response_with_no_text_is_an_invalid_answer() -> None:
    message = response_message("end_turn", [])

    with pytest.raises(LLMInvalidAnswerError):
        read_answer(message, AgentAnswer)


@pytest.mark.parametrize(
    ("sdk_error", "expected_error"),
    [
        pytest.param(status_error(429), LLMRateLimitedError, id="429 rate limit"),
        pytest.param(
            status_error(429, error_class=anthropic.EnforcedSpendLimitReachedError),
            LLMCallRejectedError,
            id="429 spending limit reached",
        ),
        pytest.param(
            status_error(429, error_class=anthropic.ContractSpendLimitReachedError),
            LLMCallRejectedError,
            id="429 contract spending limit reached",
        ),
        pytest.param(status_error(529), LLMOverloadedError, id="529 overloaded"),
        pytest.param(status_error(500), LLMProviderUnavailableError, id="500 server error"),
        pytest.param(status_error(503), LLMProviderUnavailableError, id="503 unavailable"),
        pytest.param(status_error(409), LLMProviderUnavailableError, id="409 lock timeout"),
        pytest.param(status_error(408), LLMTimedOutError, id="408 request timeout"),
        pytest.param(status_error(400), LLMCallRejectedError, id="400 bad request"),
        pytest.param(status_error(401), LLMCallRejectedError, id="401 wrong key"),
        pytest.param(status_error(404), LLMCallRejectedError, id="404 unknown model"),
        pytest.param(
            status_error(503, headers={"x-should-retry": "false"}),
            LLMCallRejectedError,
            id="server says do not retry",
        ),
        pytest.param(
            anthropic.APITimeoutError(request=API_REQUEST), LLMTimedOutError, id="SDK timeout"
        ),
        pytest.param(
            anthropic.APIConnectionError(request=API_REQUEST),
            LLMProviderUnavailableError,
            id="connection failed",
        ),
    ],
)
def test_each_sdk_failure_becomes_the_typed_error_the_failure_policy_decides_by(
    sdk_error: anthropic.APIError, expected_error: type[LLMProviderError]
) -> None:
    typed_error = typed_error_for(sdk_error)

    assert type(typed_error) is expected_error


def test_the_typed_error_keeps_the_message_of_the_sdk() -> None:
    typed_error = typed_error_for(status_error(400))

    assert "status 400" in str(typed_error)


async def test_a_provider_with_no_api_key_rejects_the_call_in_plain_words() -> None:
    provider = ClaudeProvider(api_key=SecretStr(""), model="any-model", max_output_tokens=100)

    with pytest.raises(LLMCallRejectedError) as rejection:
        await provider.generate_answer("A system prompt.", "A request.", AgentAnswer)

    assert str(rejection.value) == (
        "ANTHROPIC_API_KEY is not set, so no LLM call can be made. "
        "Set it in .env and restart the service."
    )


def test_the_api_key_is_removed_from_the_message_of_an_error() -> None:
    error_that_names_the_key = LLMCallRejectedError("The key secret-key-123 may not use this model")

    safe_error = hide_api_key(error_that_names_the_key, api_key="secret-key-123")

    assert isinstance(safe_error, LLMCallRejectedError)
    assert str(safe_error) == "The key [hidden] may not use this model"


def test_removing_the_api_key_keeps_the_numbers_of_the_call() -> None:
    error_with_numbers = LLMCallRejectedError("The key secret-key-123 may not use this model")
    error_with_numbers.usage = LLMCallUsage(input_tokens=900, output_tokens=40, duration_ms=1200)

    safe_error = hide_api_key(error_with_numbers, api_key="secret-key-123")

    assert safe_error.usage == LLMCallUsage(input_tokens=900, output_tokens=40, duration_ms=1200)
