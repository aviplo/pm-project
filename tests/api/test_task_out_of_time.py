"""A task that runs out of time: it fails, its running calls are cut and what completed is kept."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from httpx import AsyncClient

from app.adapters.llm.errors import LLMRateLimitedError
from app.adapters.llm.fake_provider import FakeLLMProvider
from tests.support import (
    LLM_CALLS_OF_A_ONE_STEP_TASK,
    ONE_STEP_PLAN_RESULT,
    ONE_STEP_PLAN_STEP_ANSWER,
    ONE_STEP_PLAN_STEPS,
    PLANNER_CALLS,
    PLANNER_INPUT_TOKENS,
    PLANNER_OUTPUT_TOKENS,
    SECONDS_TO_WAIT_FOR_A_STEP,
    STEP_INPUT_TOKENS,
    STEP_OUTPUT_TOKENS,
    RecordedWaits,
    held_for_ever,
    planner_answer,
    status_by_step_id,
    step_answer,
    step_calls_made,
    submit_task,
    trace_entry_of,
    wait_until_the_provider_has_been_called,
)

GOAL = "Compare Python and JavaScript"
# The shortest deadline there is, for a task whose first call is held open: nothing has to
# finish before the deadline, so the test waits one real second on any machine.
ONE_SECOND = 1
TASK_WITH_A_ONE_SECOND_DEADLINE = {"goal": GOAL, "deadline": ONE_SECOND}
# For a task that must get some work done before a later call is held open. The deadline is
# the time the other tests already give a step to happen, so it asks no more of a slow
# machine than they do. Each such test waits these seconds for real.
TASK_WITH_TIME_FOR_ITS_FIRST_CALLS = {"goal": GOAL, "deadline": SECONDS_TO_WAIT_FOR_A_STEP}
# Longer than any machine needs to answer a cancel.
TASK_WITH_A_DEADLINE_THAT_WILL_NOT_PASS = {"goal": GOAL, "deadline": 300}
TASK_OUT_OF_TIME_REASON = "The task did not finish before its deadline."
STEP_OUT_OF_TIME_REASON = "The task ran out of time before this step finished."
PYTHON_INSTRUCTION = "Gather the facts about Python."
JAVASCRIPT_INSTRUCTION = "Gather the facts about JavaScript."
# Steps 1 and 2 start together; step 3 can start once step 2 has completed.
PLAN_STEPS: list[dict[str, Any]] = [
    {
        "id": "step_1",
        "agent": "research",
        "action": "search",
        "input": PYTHON_INSTRUCTION,
        "dependencies": [],
    },
    {
        "id": "step_2",
        "agent": "research",
        "action": "search",
        "input": JAVASCRIPT_INSTRUCTION,
        "dependencies": [],
    },
    {
        "id": "step_3",
        "agent": "writing",
        "action": "compose",
        "input": "Describe JavaScript for a beginner.",
        "dependencies": ["step_2"],
    },
]
CALLS_OF_THE_FIRST_AND_THE_SECOND_STEP = 2


async def test_a_task_that_runs_out_of_time_during_execution_fails_and_keeps_what_completed(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(planner_answer(PLAN_STEPS))
    fake_llm_provider.queue_outcome_for_requests_containing(
        PYTHON_INSTRUCTION, step_answer("Python reads like plain English.")
    )
    fake_llm_provider.queue_outcome_for_requests_containing(
        JAVASCRIPT_INSTRUCTION, held_for_ever(step_answer("JavaScript runs in every browser."))
    )

    task_id = await submit_task(client, TASK_WITH_TIME_FOR_ITS_FIRST_CALLS)
    await wait_for_background_work()

    task = (await client.get(f"/tasks/{task_id}")).json()
    assert task["status"] == "failed"
    assert task["error"] == TASK_OUT_OF_TIME_REASON
    assert status_by_step_id(task) == {
        "step_1": "completed",
        "step_2": "cancelled",
        "step_3": "pending",
    }
    assert trace_entry_of(task, "step_1")["output"]["content"] == "Python reads like plain English."
    cut_step = trace_entry_of(task, "step_2")
    assert cut_step["error"] == STEP_OUT_OF_TIME_REASON
    assert cut_step["output"] is None
    assert task["progress"]["current_step"] is None
    # Neither step 3 nor the synthesizer was called once the time had run out.
    assert step_calls_made(fake_llm_provider) == CALLS_OF_THE_FIRST_AND_THE_SECOND_STEP
    result = (await client.get(f"/tasks/{task_id}/result")).json()
    assert result["status"] == "failed"
    assert result["result"] is None


async def test_a_task_that_runs_out_of_time_during_planning_fails_without_a_plan(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(held_for_ever(planner_answer(ONE_STEP_PLAN_STEPS)))

    task_id = await submit_task(client, TASK_WITH_A_ONE_SECOND_DEADLINE)
    await wait_for_background_work()

    task = (await client.get(f"/tasks/{task_id}")).json()
    assert task["status"] == "failed"
    assert task["error"] == TASK_OUT_OF_TIME_REASON
    assert task["plan"] is None
    assert task["execution_trace"] == []
    # Nothing was called after the planner call that was cut.
    assert len(fake_llm_provider.calls) <= PLANNER_CALLS


async def test_a_task_that_runs_out_of_time_during_synthesis_fails_and_has_no_result(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS),
        ONE_STEP_PLAN_STEP_ANSWER,
        held_for_ever(ONE_STEP_PLAN_RESULT),
    )

    task_id = await submit_task(client, TASK_WITH_TIME_FOR_ITS_FIRST_CALLS)
    await wait_for_background_work()

    result = (await client.get(f"/tasks/{task_id}/result")).json()
    assert result["status"] == "failed"
    assert result["error"] == TASK_OUT_OF_TIME_REASON
    assert result["result"] is None
    # Every step had completed, so no step was cut and its output stays readable.
    assert trace_entry_of(result, "step_1")["status"] == "completed"
    # The planner's call and the step's call are counted; the cut synthesizer call is not.
    assert result["total_tokens"] == (
        PLANNER_INPUT_TOKENS + PLANNER_OUTPUT_TOKENS + STEP_INPUT_TOKENS + STEP_OUTPUT_TOKENS
    )
    assert len(fake_llm_provider.calls) == LLM_CALLS_OF_A_ONE_STEP_TASK


async def test_a_task_that_runs_out_of_time_during_a_wait_between_attempts_sends_no_further_call(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    waits_between_attempts: RecordedWaits,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    # The wait after the first failed call is never ended, so the time runs out during it.
    waits_between_attempts.held_until = asyncio.Event()
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS),
        LLMRateLimitedError("Too many requests"),
        ONE_STEP_PLAN_STEP_ANSWER,
    )

    task_id = await submit_task(client, TASK_WITH_TIME_FOR_ITS_FIRST_CALLS)
    await wait_for_background_work()

    task = (await client.get(f"/tasks/{task_id}")).json()
    assert task["status"] == "failed"
    assert task["error"] == TASK_OUT_OF_TIME_REASON
    cut_step = trace_entry_of(task, "step_1")
    assert cut_step["status"] == "cancelled"
    assert cut_step["error"] == STEP_OUT_OF_TIME_REASON
    # The attempt that came back before the time ran out stays counted.
    assert cut_step["attempts"] == 1
    assert step_calls_made(fake_llm_provider) == 1


async def test_a_task_that_ran_out_of_time_cannot_be_cancelled_afterwards(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(held_for_ever(planner_answer(ONE_STEP_PLAN_STEPS)))
    task_id = await submit_task(client, TASK_WITH_A_ONE_SECOND_DEADLINE)
    await wait_for_background_work()

    cancel_response = await client.post(f"/tasks/{task_id}/cancel")

    assert cancel_response.status_code == 409
    task = (await client.get(f"/tasks/{task_id}")).json()
    assert task["status"] == "failed"
    assert task["error"] == TASK_OUT_OF_TIME_REASON


async def test_a_cancelled_task_with_a_deadline_stays_cancelled_and_leaves_no_work_behind(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(held_for_ever(planner_answer(ONE_STEP_PLAN_STEPS)))
    task_id = await submit_task(client, TASK_WITH_A_DEADLINE_THAT_WILL_NOT_PASS)
    await wait_until_the_provider_has_been_called(fake_llm_provider)

    await client.post(f"/tasks/{task_id}/cancel")
    # Returns at once only when the cancel left nothing behind that could still act when
    # the deadline passes; it would wait for the whole deadline otherwise.
    async with asyncio.timeout(SECONDS_TO_WAIT_FOR_A_STEP):
        await wait_for_background_work()

    task = (await client.get(f"/tasks/{task_id}")).json()
    assert task["status"] == "cancelled"
    assert task["error"] is None
