"""A skipped step: what a client reads about it, and which failed step it names."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from httpx import AsyncClient

from app.adapters.llm.errors import LLMCallRejectedError, LLMRateLimitedError
from app.adapters.llm.fake_provider import FakeLLMProvider
from tests.support import (
    RecordedWaits,
    planner_answer,
    read_the_task_once_the_step_is,
    status_by_step_id,
)

TASK = {"goal": "Compare Python and JavaScript"}
PYTHON_INSTRUCTION = "Gather the facts about Python."
JAVASCRIPT_INSTRUCTION = "Gather the facts about JavaScript."
# Step 3 is built on both of the steps that start together.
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
        "input": "Write the comparison.",
        "dependencies": ["step_1", "step_2"],
    },
]


def trace_entry_of(task_or_result: dict[str, Any], step_id: str) -> dict[str, Any]:
    entry_by_step_id = {entry["step_id"]: entry for entry in task_or_result["execution_trace"]}
    entry: dict[str, Any] = entry_by_step_id[step_id]
    return entry


async def test_a_skipped_step_is_in_the_trace_of_the_task_and_of_its_result_with_its_reason(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(planner_answer(PLAN_STEPS))
    fake_llm_provider.queue_outcome_for_requests_containing(
        PYTHON_INSTRUCTION, LLMCallRejectedError("The request was rejected")
    )
    fake_llm_provider.queue_outcome_for_requests_containing(
        JAVASCRIPT_INSTRUCTION, LLMCallRejectedError("The request was rejected")
    )

    submission = await client.post("/tasks", json=TASK)
    task_id = submission.json()["task_id"]
    await wait_for_background_work()

    task_response = await client.get(f"/tasks/{task_id}")
    result_response = await client.get(f"/tasks/{task_id}/result")
    skipped_entry = {
        "step_id": "step_3",
        "agent": "writing",
        "status": "skipped",
        "output": None,
        "tokens_used": 0,
        "execution_time_ms": 0,
        "attempts": 0,
        "error": "Skipped because step 'step_1' failed.",
    }
    assert task_response.status_code == 200
    assert trace_entry_of(task_response.json(), "step_3") == skipped_entry
    assert result_response.status_code == 200
    assert trace_entry_of(result_response.json(), "step_3") == skipped_entry
    # The skip is recorded with the failure, so its entry follows the failed step's entry.
    step_ids_in_the_trace = [entry["step_id"] for entry in task_response.json()["execution_trace"]]
    assert step_ids_in_the_trace.index("step_1") < step_ids_in_the_trace.index("step_3")


async def test_a_step_built_on_two_failed_steps_names_the_one_that_failed_first(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    waits_between_attempts: RecordedWaits,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    # Step 1 is held in the wait before its second attempt, so step 2 fails first although
    # it comes second in the plan.
    waits_between_attempts.held_until = asyncio.Event()
    fake_llm_provider.queue_outcomes(planner_answer(PLAN_STEPS))
    for _ in range(3):
        fake_llm_provider.queue_outcome_for_requests_containing(
            PYTHON_INSTRUCTION, LLMRateLimitedError("Too many requests")
        )
    fake_llm_provider.queue_outcome_for_requests_containing(
        JAVASCRIPT_INSTRUCTION, LLMCallRejectedError("The request was rejected")
    )

    submission = await client.post("/tasks", json=TASK)
    task_id = submission.json()["task_id"]
    task_at_the_first_failure = await read_the_task_once_the_step_is(
        client, task_id, "step_2", "failed"
    )
    waits_between_attempts.held_until.set()
    await wait_for_background_work()

    assert status_by_step_id(task_at_the_first_failure) == {
        "step_1": "running",
        "step_2": "failed",
        "step_3": "skipped",
    }
    task = (await client.get(f"/tasks/{task_id}")).json()
    assert status_by_step_id(task) == {
        "step_1": "failed",
        "step_2": "failed",
        "step_3": "skipped",
    }
    assert trace_entry_of(task, "step_3")["error"] == "Skipped because step 'step_2' failed."
    # The task names every failed step, in the order the steps failed.
    assert task["error"] == (
        "Step 'step_2' failed. The agent call failed (LLMCallRejectedError): "
        "The request was rejected "
        "Step 'step_1' failed. The agent call failed (LLMRateLimitedError): Too many requests"
    )
