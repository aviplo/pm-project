"""Retries of the planner's and the synthesizer's LLM calls: the same rules as for a step."""

from collections.abc import Awaitable, Callable
from typing import Any

from httpx import AsyncClient

from app.adapters.llm.errors import (
    LLMCallRejectedError,
    LLMOverloadedError,
    LLMProviderUnavailableError,
    LLMRateLimitedError,
    LLMTimedOutError,
)
from app.adapters.llm.fake_provider import FakeLLMProvider, ScriptedOutcome
from app.adapters.llm.provider import LLMCallUsage
from tests.support import (
    ONE_STEP_PLAN_RESULT,
    ONE_STEP_PLAN_STEP_ANSWER,
    ONE_STEP_PLAN_STEPS,
    PLANNER_INPUT_TOKENS,
    PLANNER_OUTPUT_TOKENS,
    STEP_INPUT_TOKENS,
    STEP_OUTPUT_TOKENS,
    SYNTHESIZER_INPUT_TOKENS,
    SYNTHESIZER_OUTPUT_TOKENS,
    RecordedWaits,
    planner_answer,
)

TASK = {"goal": "Explain what a DAG is"}
# The agent "translator" does not exist, so the planner is asked to repair this plan.
INVALID_PLAN_STEPS = [{**ONE_STEP_PLAN_STEPS[0], "agent": "translator"}]
TOKENS_OF_A_TASK_WITH_NO_FAILED_CALL = (
    PLANNER_INPUT_TOKENS
    + PLANNER_OUTPUT_TOKENS
    + STEP_INPUT_TOKENS
    + STEP_OUTPUT_TOKENS
    + SYNTHESIZER_INPUT_TOKENS
    + SYNTHESIZER_OUTPUT_TOKENS
)
INPUT_TOKENS_OF_THE_STOPPED_ANSWER, OUTPUT_TOKENS_OF_THE_STOPPED_ANSWER = 2100, 120


def answer_the_provider_stopped_for_taking_too_long() -> LLMTimedOutError:
    """The one retried error that is paid for: the response arrived, with its token counts,
    but the provider had stopped the answer before it was complete."""
    error = LLMTimedOutError("The provider stopped the answer because it took too long")
    error.usage = LLMCallUsage(
        INPUT_TOKENS_OF_THE_STOPPED_ANSWER, OUTPUT_TOKENS_OF_THE_STOPPED_ANSWER, duration_ms=900
    )
    return error


async def test_a_planner_call_that_fails_once_succeeds_on_its_second_attempt(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    result = await run_a_task_to_its_result(
        client,
        fake_llm_provider,
        wait_for_background_work,
        answer_the_provider_stopped_for_taking_too_long(),
        planner_answer(ONE_STEP_PLAN_STEPS),
        ONE_STEP_PLAN_STEP_ANSWER,
        ONE_STEP_PLAN_RESULT,
    )

    assert result["status"] == "completed"
    assert result["error"] is None
    # The failed attempt is paid for like every other call.
    assert result["total_tokens"] == (
        TOKENS_OF_A_TASK_WITH_NO_FAILED_CALL
        + INPUT_TOKENS_OF_THE_STOPPED_ANSWER
        + OUTPUT_TOKENS_OF_THE_STOPPED_ANSWER
    )


async def test_a_synthesizer_call_that_fails_once_succeeds_on_its_second_attempt(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    result = await run_a_task_to_its_result(
        client,
        fake_llm_provider,
        wait_for_background_work,
        planner_answer(ONE_STEP_PLAN_STEPS),
        ONE_STEP_PLAN_STEP_ANSWER,
        answer_the_provider_stopped_for_taking_too_long(),
        ONE_STEP_PLAN_RESULT,
    )

    assert result["status"] == "completed"
    assert result["result"]["content"] == "A DAG is a graph with no cycles."
    assert result["total_tokens"] == (
        TOKENS_OF_A_TASK_WITH_NO_FAILED_CALL
        + INPUT_TOKENS_OF_THE_STOPPED_ANSWER
        + OUTPUT_TOKENS_OF_THE_STOPPED_ANSWER
    )


async def test_a_planner_error_that_cannot_pass_by_itself_fails_the_task_at_once(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
    waits_between_attempts: RecordedWaits,
) -> None:
    # A second call would find the plan and go on.
    result = await run_a_task_to_its_result(
        client,
        fake_llm_provider,
        wait_for_background_work,
        LLMCallRejectedError("The request is not valid"),
        planner_answer(ONE_STEP_PLAN_STEPS),
    )

    assert result["status"] == "failed"
    assert result["error"] == (
        "The planner call failed (LLMCallRejectedError): The request is not valid"
    )
    assert len(fake_llm_provider.calls) == 1
    assert waits_between_attempts.requested_seconds == []


async def test_one_planner_call_is_sent_six_times_at_most_whatever_the_mix_of_errors(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    # Counted by type, the sixth error would get another attempt: it is the third overload,
    # and an overload gets four attempts. A seventh call would find the plan and go on.
    result = await run_a_task_to_its_result(
        client,
        fake_llm_provider,
        wait_for_background_work,
        LLMRateLimitedError("Too many requests"),
        LLMProviderUnavailableError("Server error"),
        LLMTimedOutError("Cut off"),
        LLMOverloadedError("Overloaded"),
        LLMOverloadedError("Overloaded"),
        LLMOverloadedError("Still overloaded"),
        planner_answer(ONE_STEP_PLAN_STEPS),
    )

    assert len(fake_llm_provider.calls) == 6
    assert result["status"] == "failed"
    assert result["error"] == "The planner call failed (LLMOverloadedError): Still overloaded"


async def test_the_repair_of_an_invalid_plan_gets_its_own_attempts(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    # A rate limit gets three attempts. The first planner call uses two failures of them;
    # if the repair call shared the count, its first rate limit would fail the task.
    result = await run_a_task_to_its_result(
        client,
        fake_llm_provider,
        wait_for_background_work,
        LLMRateLimitedError("Too many requests"),
        LLMRateLimitedError("Too many requests"),
        planner_answer(INVALID_PLAN_STEPS),
        LLMRateLimitedError("Too many requests"),
        LLMRateLimitedError("Too many requests"),
        planner_answer(ONE_STEP_PLAN_STEPS),
        ONE_STEP_PLAN_STEP_ANSWER,
        ONE_STEP_PLAN_RESULT,
    )

    assert result["status"] == "completed"
    assert result["error"] is None


async def run_a_task_to_its_result(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
    *outcomes: ScriptedOutcome,
) -> dict[str, Any]:
    """Runs a task to its end and returns what `GET /tasks/{id}/result` shows of it.

    The outcomes are played in order, from the first planner call on.
    """
    fake_llm_provider.queue_outcomes(*outcomes)
    submission = await client.post("/tasks", json=TASK)
    await wait_for_background_work()
    result: dict[str, Any] = (
        await client.get(f"/tasks/{submission.json()['task_id']}/result")
    ).json()
    return result
