"""Cancelling a task: what stops, what is kept, and what the answer holds."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Any

from httpx import AsyncClient

from app.adapters.llm.errors import LLMCallRejectedError, LLMRateLimitedError
from app.adapters.llm.fake_provider import FakeLLMProvider
from tests.support import (
    ONE_STEP_PLAN_RESULT,
    ONE_STEP_PLAN_STEP_ANSWER,
    ONE_STEP_PLAN_STEPS,
    PLANNER_CALLS,
    PLANNER_INPUT_TOKENS,
    PLANNER_OUTPUT_TOKENS,
    STEP_INPUT_TOKENS,
    STEP_OUTPUT_TOKENS,
    UNKNOWN_TASK_ID,
    RecordedWaits,
    planner_answer,
    read_the_task_once_the_step_is,
    status_by_step_id,
    step_answer,
    step_calls_made,
    trace_entry_of,
    wait_until_the_provider_has_been_called,
)

TASK = {"goal": "Compare Python and JavaScript"}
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
STEP_CANCELLED_REASON = "The task was cancelled before this step finished."


async def test_cancel_during_execution_cuts_the_running_step_and_keeps_the_completed_one(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    # The call of step 2 is held open, so step 2 is running when the cancel arrives.
    let_the_second_step_answer = asyncio.Event()
    fake_llm_provider.queue_outcomes(planner_answer(PLAN_STEPS))
    fake_llm_provider.queue_outcome_for_requests_containing(
        PYTHON_INSTRUCTION, step_answer("Python reads like plain English.")
    )
    fake_llm_provider.queue_outcome_for_requests_containing(
        JAVASCRIPT_INSTRUCTION,
        replace(
            step_answer("JavaScript runs in every browser."), held_until=let_the_second_step_answer
        ),
    )
    submission = await client.post("/tasks", json=TASK)
    task_id = submission.json()["task_id"]
    await read_the_task_once_the_step_is(client, task_id, "step_1", "completed")
    # Step 2 may still be waiting for a free call slot; the cancel must find its call open.
    calls_of_the_first_and_the_second_step = 2
    await wait_until_the_provider_has_been_called(
        fake_llm_provider, PLANNER_CALLS + calls_of_the_first_and_the_second_step
    )

    cancel_response = await client.post(f"/tasks/{task_id}/cancel")
    # Had the call of step 2 not been cut, it would answer now and step 3 would be called.
    let_the_second_step_answer.set()
    await wait_for_background_work()

    assert cancel_response.status_code == 200
    answer = cancel_response.json()
    assert answer["task_id"] == task_id
    assert answer["status"] == "cancelled"
    assert [entry["step_id"] for entry in answer["completed_steps"]] == ["step_1"]
    assert answer["completed_steps"][0]["output"]["content"] == "Python reads like plain English."
    task = (await client.get(f"/tasks/{task_id}")).json()
    assert task["status"] == "cancelled"
    assert task["error"] is None
    assert status_by_step_id(task) == {
        "step_1": "completed",
        "step_2": "cancelled",
        "step_3": "pending",
    }
    assert trace_entry_of(task, "step_2") == {
        "step_id": "step_2",
        "agent": "research",
        "status": "cancelled",
        "output": None,
        # The call that was cut reported nothing, so nothing is counted for it.
        "tokens_used": 0,
        "execution_time_ms": 0,
        "attempts": 0,
        "error": STEP_CANCELLED_REASON,
    }
    assert task["progress"] == {"total_steps": 3, "completed_steps": 1, "current_step": None}
    assert step_calls_made(fake_llm_provider) == calls_of_the_first_and_the_second_step


async def test_cancel_during_a_wait_between_attempts_ends_the_wait_and_sends_no_further_call(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    waits_between_attempts: RecordedWaits,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    # The wait after the first failed call is held open, so the cancel arrives during it.
    waits_between_attempts.held_until = asyncio.Event()
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS),
        LLMRateLimitedError("Too many requests"),
        ONE_STEP_PLAN_STEP_ANSWER,
    )
    submission = await client.post("/tasks", json=TASK)
    task_id = submission.json()["task_id"]
    await waits_between_attempts.a_wait_was_requested.wait()

    cancel_response = await client.post(f"/tasks/{task_id}/cancel")
    # Had the wait not been cut, it would end now and the call would be sent again.
    waits_between_attempts.held_until.set()
    await wait_for_background_work()

    assert cancel_response.json()["completed_steps"] == []
    task = (await client.get(f"/tasks/{task_id}")).json()
    assert task["status"] == "cancelled"
    cancelled_entry = trace_entry_of(task, "step_1")
    assert cancelled_entry["status"] == "cancelled"
    # The attempt that came back before the cancel stays counted.
    assert cancelled_entry["attempts"] == 1
    assert step_calls_made(fake_llm_provider) == 1


async def test_cancel_during_planning_cuts_the_planner_call_and_leaves_no_plan(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    let_the_planner_answer = asyncio.Event()
    fake_llm_provider.queue_outcomes(
        replace(planner_answer(ONE_STEP_PLAN_STEPS), held_until=let_the_planner_answer)
    )
    submission = await client.post("/tasks", json=TASK)
    task_id = submission.json()["task_id"]
    await wait_until_the_provider_has_been_called(fake_llm_provider)

    cancel_response = await client.post(f"/tasks/{task_id}/cancel")
    let_the_planner_answer.set()
    await wait_for_background_work()

    assert cancel_response.status_code == 200
    assert cancel_response.json() == {
        "task_id": task_id,
        "status": "cancelled",
        "completed_steps": [],
    }
    task = (await client.get(f"/tasks/{task_id}")).json()
    assert task["status"] == "cancelled"
    assert task["plan"] is None
    assert task["error"] is None
    # The planner call was cut, so it is recorded nowhere and no step was called.
    result = (await client.get(f"/tasks/{task_id}/result")).json()
    assert result["total_tokens"] == 0
    assert len(fake_llm_provider.calls) == PLANNER_CALLS


async def test_cancel_during_synthesis_lists_every_step_and_writes_no_result(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    let_the_synthesizer_answer = asyncio.Event()
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS),
        ONE_STEP_PLAN_STEP_ANSWER,
        replace(ONE_STEP_PLAN_RESULT, held_until=let_the_synthesizer_answer),
    )
    submission = await client.post("/tasks", json=TASK)
    task_id = submission.json()["task_id"]
    planner_step_and_synthesizer_calls = 3
    await wait_until_the_provider_has_been_called(
        fake_llm_provider, planner_step_and_synthesizer_calls
    )

    cancel_response = await client.post(f"/tasks/{task_id}/cancel")
    let_the_synthesizer_answer.set()
    await wait_for_background_work()

    assert [entry["step_id"] for entry in cancel_response.json()["completed_steps"]] == ["step_1"]
    result_response = await client.get(f"/tasks/{task_id}/result")
    assert result_response.status_code == 200
    result = result_response.json()
    assert result["status"] == "cancelled"
    assert result["result"] is None
    assert result["error"] is None
    # The planner's call and the step's call are counted; the cut synthesizer call is not.
    assert result["total_tokens"] == (
        PLANNER_INPUT_TOKENS + PLANNER_OUTPUT_TOKENS + STEP_INPUT_TOKENS + STEP_OUTPUT_TOKENS
    )


async def test_cancel_of_an_unknown_task_is_not_found(client: AsyncClient) -> None:
    response = await client.post(f"/tasks/{UNKNOWN_TASK_ID}/cancel")

    assert response.status_code == 404
    assert response.json() == {"detail": "Task not found"}


async def test_cancel_of_a_completed_task_is_refused_and_changes_nothing(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS), ONE_STEP_PLAN_STEP_ANSWER, ONE_STEP_PLAN_RESULT
    )
    submission = await client.post("/tasks", json=TASK)
    task_id = submission.json()["task_id"]
    await wait_for_background_work()

    response = await client.post(f"/tasks/{task_id}/cancel")

    assert response.status_code == 409
    assert response.json() == {"detail": "The task has already ended with the status 'completed'."}
    result = (await client.get(f"/tasks/{task_id}/result")).json()
    assert result["status"] == "completed"
    assert result["result"]["content"] == "A DAG is a graph with no cycles."


async def test_cancel_of_a_failed_task_is_refused_and_changes_nothing(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS), LLMCallRejectedError("The request was rejected")
    )
    submission = await client.post("/tasks", json=TASK)
    task_id = submission.json()["task_id"]
    await wait_for_background_work()

    response = await client.post(f"/tasks/{task_id}/cancel")

    assert response.status_code == 409
    assert response.json() == {"detail": "The task has already ended with the status 'failed'."}
    task = (await client.get(f"/tasks/{task_id}")).json()
    assert task["status"] == "failed"
    assert task["error"] is not None


async def test_cancel_of_a_cancelled_task_gives_the_same_answer_again(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS),
        ONE_STEP_PLAN_STEP_ANSWER,
        replace(ONE_STEP_PLAN_RESULT, held_until=asyncio.Event()),
    )
    submission = await client.post("/tasks", json=TASK)
    task_id = submission.json()["task_id"]
    planner_step_and_synthesizer_calls = 3
    await wait_until_the_provider_has_been_called(
        fake_llm_provider, planner_step_and_synthesizer_calls
    )
    first_response = await client.post(f"/tasks/{task_id}/cancel")
    task_after_the_first_cancel = (await client.get(f"/tasks/{task_id}")).json()

    second_response = await client.post(f"/tasks/{task_id}/cancel")

    assert second_response.status_code == 200
    assert second_response.json() == first_response.json()
    assert second_response.json()["status"] == "cancelled"
    # Nothing was written the second time, not even the time of the last change.
    assert (await client.get(f"/tasks/{task_id}")).json() == task_after_the_first_cancel
