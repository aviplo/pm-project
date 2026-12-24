"""Retries of a step's LLM call: which errors are sent again, how often, and what the step
shows of its attempts."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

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
from app.adapters.llm.fake_provider import FakeLLMProvider, ScriptedOutcome
from app.adapters.llm.provider import LLMCallUsage
from tests.support import (
    ONE_STEP_PLAN_RESULT,
    ONE_STEP_PLAN_STEP_ANSWER,
    ONE_STEP_PLAN_STEPS,
    SECONDS_TO_WAIT_FOR_A_CALL,
    RecordedWaits,
    planner_answer,
    step_answer,
    step_calls_made,
)

TASK = {"goal": "Explain what a DAG is"}
# The service adds a random part of up to a quarter to every wait.
LARGEST_JITTER_AS_A_SHARE_OF_THE_WAIT = 0.25
# How many calls a step makes when every one of them fails with the same error. The numbers
# are those of the policy table in DECISIONS.md, section 4.
CALLS_BY_TYPE_OF_ERROR: dict[type[LLMProviderError], int] = {
    LLMRateLimitedError: 3,
    LLMProviderUnavailableError: 3,
    LLMTimedOutError: 2,
    LLMOverloadedError: 4,
    LLMRefusedError: 1,
    LLMCallRejectedError: 1,
    LLMInvalidAnswerError: 1,
    LLMOutputCutOffError: 1,
}


def failed_call(error: LLMProviderError, duration_ms: int) -> LLMProviderError:
    """An error for which no response arrived: it has a time and no tokens."""
    error.usage = LLMCallUsage(input_tokens=0, output_tokens=0, duration_ms=duration_ms)
    return error


def timeout_on_the_side_of_the_provider() -> LLMTimedOutError:
    """The provider gave up in the middle of its answer: unlike our own cut-off, this
    response arrived, so the tokens it used are known and were paid for."""
    timed_out_error = LLMTimedOutError("The provider stopped the answer after its own time limit")
    timed_out_error.usage = LLMCallUsage(input_tokens=800, output_tokens=5000, duration_ms=60000)
    return timed_out_error


async def test_a_step_whose_call_fails_once_succeeds_on_its_second_attempt(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    task = await run_a_one_step_task(
        client,
        fake_llm_provider,
        wait_for_background_work,
        timeout_on_the_side_of_the_provider(),
        replace(ONE_STEP_PLAN_STEP_ANSWER, duration_ms=1500),
        ONE_STEP_PLAN_RESULT,
    )

    assert task["status"] == "completed"
    # The numbers of the step are the sums over both calls: 5800 + 1000 tokens and
    # 60000 + 1500 ms.
    assert task["execution_trace"] == [
        {
            "step_id": "step_1",
            "agent": "writing",
            "status": "completed",
            "output": {
                "content": "A DAG is a graph with no cycles.",
                "sources": [],
                "confidence": 0.9,
            },
            "tokens_used": 6800,
            "execution_time_ms": 61500,
            "attempts": 2,
        }
    ]
    assert task["plan"]["steps"][0]["attempts"] == 2


async def test_a_step_fails_after_its_last_attempt_with_the_reason_of_the_last_error(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    task = await run_a_one_step_task(
        client,
        fake_llm_provider,
        wait_for_background_work,
        failed_call(LLMRateLimitedError("Too many requests"), duration_ms=400),
        failed_call(LLMRateLimitedError("Too many requests again"), duration_ms=500),
        failed_call(LLMRateLimitedError("Still too many requests"), duration_ms=600),
    )

    assert step_calls_made(fake_llm_provider) == 3
    assert task["status"] == "failed"
    assert task["execution_trace"] == [
        {
            "step_id": "step_1",
            "agent": "writing",
            "status": "failed",
            "output": None,
            "tokens_used": 0,
            "execution_time_ms": 1500,
            "attempts": 3,
            "error": "The agent call failed (LLMRateLimitedError): Still too many requests",
        }
    ]


@pytest.mark.parametrize(
    "error_that_cannot_pass_by_itself",
    [
        pytest.param(LLMRefusedError(), id="a refusal"),
        pytest.param(step_answer(""), id="an answer that breaks a content rule"),
    ],
)
async def test_an_error_that_cannot_pass_by_itself_is_not_sent_again(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
    waits_between_attempts: RecordedWaits,
    error_that_cannot_pass_by_itself: ScriptedOutcome,
) -> None:
    task = await run_a_one_step_task(
        client, fake_llm_provider, wait_for_background_work, error_that_cannot_pass_by_itself
    )

    assert step_calls_made(fake_llm_provider) == 1
    assert task["plan"]["steps"][0]["status"] == "failed"
    assert task["plan"]["steps"][0]["attempts"] == 1
    assert waits_between_attempts.requested_seconds == []


@pytest.mark.parametrize(
    ("errors_in_a_row", "waits_of_the_policy"),
    [
        pytest.param(
            [LLMRateLimitedError("Too many requests") for _ in range(3)],
            [5, 20],
            id="a rate limit waits 5 and 20 seconds",
        ),
        pytest.param(
            [LLMProviderUnavailableError("Server error") for _ in range(3)],
            [5, 20],
            id="an unavailable provider waits 5 and 20 seconds",
        ),
        pytest.param(
            [LLMTimedOutError("Cut off") for _ in range(2)],
            [],
            id="a timeout is sent again at once",
        ),
        pytest.param(
            [LLMOverloadedError("Overloaded") for _ in range(4)],
            [15, 30, 60],
            id="an overload waits 15, 30 and 60 seconds",
        ),
    ],
)
async def test_the_wait_before_another_attempt_depends_on_the_type_of_error(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
    waits_between_attempts: RecordedWaits,
    errors_in_a_row: list[LLMProviderError],
    waits_of_the_policy: list[float],
) -> None:
    await run_a_one_step_task(client, fake_llm_provider, wait_for_background_work, *errors_in_a_row)

    assert step_calls_made(fake_llm_provider) == len(errors_in_a_row)
    requested_waits = waits_between_attempts.requested_seconds
    assert len(requested_waits) == len(waits_of_the_policy)
    for requested_wait, wait_of_the_policy in zip(
        requested_waits, waits_of_the_policy, strict=True
    ):
        longest_wait = wait_of_the_policy * (1 + LARGEST_JITTER_AS_A_SHARE_OF_THE_WAIT)
        # Longer than the wait of the policy: the jitter is a random part and never nothing.
        assert wait_of_the_policy < requested_wait <= longest_wait


async def test_a_rate_limit_and_an_unavailable_provider_share_their_three_attempts(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
    waits_between_attempts: RecordedWaits,
) -> None:
    # A fourth call would find this answer and complete the step.
    task = await run_a_one_step_task(
        client,
        fake_llm_provider,
        wait_for_background_work,
        LLMRateLimitedError("Too many requests"),
        LLMProviderUnavailableError("Server error"),
        LLMRateLimitedError("Still too many requests"),
        ONE_STEP_PLAN_STEP_ANSWER,
    )

    assert step_calls_made(fake_llm_provider) == 3
    assert task["plan"]["steps"][0]["status"] == "failed"
    # The second wait is the longer one, although the error before it was of another type.
    first_wait, second_wait = waits_between_attempts.requested_seconds
    assert 5 <= first_wait < 20 <= second_wait


async def test_a_timeout_and_an_overload_each_count_their_own_attempts(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    # A third rate limit would end the step, and a timeout alone gets one more attempt.
    task = await run_a_one_step_task(
        client,
        fake_llm_provider,
        wait_for_background_work,
        LLMRateLimitedError("Too many requests"),
        LLMRateLimitedError("Too many requests"),
        LLMTimedOutError("Cut off"),
        ONE_STEP_PLAN_STEP_ANSWER,
        ONE_STEP_PLAN_RESULT,
    )

    assert task["status"] == "completed"
    assert task["plan"]["steps"][0]["attempts"] == 4


async def test_a_step_makes_six_calls_at_most_whatever_the_mix_of_errors(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    # Counted by type, the sixth error would get another attempt: it is the third overload,
    # and an overload gets four attempts. A seventh call would find this answer and complete
    # the step.
    task = await run_a_one_step_task(
        client,
        fake_llm_provider,
        wait_for_background_work,
        LLMRateLimitedError("Too many requests"),
        LLMProviderUnavailableError("Server error"),
        LLMTimedOutError("Cut off"),
        LLMOverloadedError("Overloaded"),
        LLMOverloadedError("Overloaded"),
        LLMOverloadedError("Still overloaded"),
        ONE_STEP_PLAN_STEP_ANSWER,
    )

    assert step_calls_made(fake_llm_provider) == 6
    step = task["plan"]["steps"][0]
    assert (step["status"], step["attempts"]) == ("failed", 6)
    assert task["error"] == (
        "Step 'step_1' failed. The agent call failed (LLMOverloadedError): Still overloaded"
    )


async def test_a_step_stays_running_while_it_waits_for_its_next_attempt(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
    waits_between_attempts: RecordedWaits,
) -> None:
    waits_between_attempts.held_until = asyncio.Event()
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS),
        LLMRateLimitedError("Too many requests"),
        ONE_STEP_PLAN_STEP_ANSWER,
        ONE_STEP_PLAN_RESULT,
    )
    submission = await client.post("/tasks", json=TASK)
    task_id = submission.json()["task_id"]
    async with asyncio.timeout(SECONDS_TO_WAIT_FOR_A_CALL):
        await waits_between_attempts.a_wait_was_requested.wait()

    task_during_the_wait = (await client.get(f"/tasks/{task_id}")).json()

    assert task_during_the_wait["status"] == "executing"
    assert task_during_the_wait["plan"]["steps"][0]["status"] == "running"
    assert task_during_the_wait["execution_trace"] == []

    waits_between_attempts.held_until.set()
    await wait_for_background_work()
    finished_task = (await client.get(f"/tasks/{task_id}")).json()
    assert finished_task["status"] == "completed"


def test_the_table_of_calls_names_every_type_of_provider_error() -> None:
    # A new type of error must be given its number of calls here, and so a decision.
    assert set(CALLS_BY_TYPE_OF_ERROR) == set(LLMProviderError.__subclasses__())


@pytest.mark.parametrize(
    ("error", "calls"),
    [
        pytest.param(LLMRateLimitedError("Too many requests"), 3, id="a rate limit"),
        pytest.param(LLMProviderUnavailableError("Server error"), 3, id="a server error"),
        pytest.param(LLMTimedOutError("Cut off"), 2, id="a timeout"),
        pytest.param(LLMOverloadedError("Overloaded"), 4, id="an overload"),
        pytest.param(LLMRefusedError(), 1, id="a refusal"),
        pytest.param(LLMCallRejectedError("The key is not allowed"), 1, id="a rejected call"),
        pytest.param(LLMInvalidAnswerError(), 1, id="an invalid answer"),
        pytest.param(LLMOutputCutOffError(), 1, id="a cut-off answer"),
    ],
)
async def test_a_step_whose_every_call_fails_makes_the_calls_of_its_type_of_error(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
    error: LLMProviderError,
    calls: int,
) -> None:
    assert CALLS_BY_TYPE_OF_ERROR[type(error)] == calls
    # More failures are scripted than the step may use, so one call too many is counted.
    one_call_too_many = calls + 1
    task = await run_a_one_step_task(
        client, fake_llm_provider, wait_for_background_work, *[error] * one_call_too_many
    )

    assert step_calls_made(fake_llm_provider) == calls
    step = task["plan"]["steps"][0]
    assert (step["status"], step["attempts"]) == ("failed", calls)


async def test_stopping_the_work_of_a_task_during_a_wait_ends_the_wait_and_makes_no_more_calls(
    application: FastAPI,
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    waits_between_attempts: RecordedWaits,
) -> None:
    waits_between_attempts.held_until = asyncio.Event()
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS),
        LLMRateLimitedError("Too many requests"),
        ONE_STEP_PLAN_STEP_ANSWER,
        ONE_STEP_PLAN_RESULT,
    )
    await client.post("/tasks", json=TASK)
    async with asyncio.timeout(SECONDS_TO_WAIT_FOR_A_CALL):
        await waits_between_attempts.a_wait_was_requested.wait()

    # The wait is never released: only the cancellation can end it.
    async with asyncio.timeout(SECONDS_TO_WAIT_FOR_A_CALL):
        await application.state.task_runner.stop()

    assert step_calls_made(fake_llm_provider) == 1


async def run_a_one_step_task(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
    *outcomes_after_the_plan: ScriptedOutcome,
) -> dict[str, Any]:
    """Runs a task whose plan has one step to its end and returns the task as a client reads it.

    The outcomes are played in order: first to the calls of the step, then to the synthesizer.
    """
    fake_llm_provider.queue_outcomes(planner_answer(ONE_STEP_PLAN_STEPS), *outcomes_after_the_plan)
    submission = await client.post("/tasks", json=TASK)
    await wait_for_background_work()
    task: dict[str, Any] = (await client.get(f"/tasks/{submission.json()['task_id']}")).json()
    return task
