"""A step that fails: what happens to the other steps and to the task."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Any

import pytest
from httpx import AsyncClient

from app.adapters.llm.errors import LLMRateLimitedError
from app.adapters.llm.fake_provider import FakeLLMProvider
from tests.support import (
    planner_answer,
    read_the_task_once_the_step_is,
    status_by_step_id,
    step_answer,
    step_calls_made,
)

TASK = {"goal": "Compare Python and JavaScript"}
PYTHON_INSTRUCTION = "Gather the facts about Python."
JAVASCRIPT_INSTRUCTION = "Gather the facts about JavaScript."
ATTEMPTS_FOR_A_RATE_LIMIT = 3
# Steps 1 and 2 start together. Steps 3 and 5 are built on step 1: step 3 itself, step 5
# through step 3. Step 4 has nothing to do with step 1 and can start once step 2 has completed.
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
        "agent": "analysis",
        "action": "compare",
        "input": "Say what Python is best at.",
        "dependencies": ["step_1"],
    },
    {
        "id": "step_4",
        "agent": "writing",
        "action": "compose",
        "input": "Describe JavaScript for a beginner.",
        "dependencies": ["step_2"],
    },
    {
        "id": "step_5",
        "agent": "writing",
        "action": "compose",
        "input": "Write the comparison.",
        "dependencies": ["step_3", "step_4"],
    },
]
SKIPPED_REASON = "Skipped because step 'step_1' failed."


def script_the_plan_and_the_second_step(
    fake_llm_provider: FakeLLMProvider, let_the_second_step_finish: asyncio.Event
) -> None:
    """Step 2 is held open until the test lets it finish, so it is running when step 1 fails."""
    fake_llm_provider.queue_outcomes(planner_answer(PLAN_STEPS))
    fake_llm_provider.queue_outcome_for_requests_containing(
        JAVASCRIPT_INSTRUCTION,
        replace(
            step_answer("JavaScript runs in every browser."), held_until=let_the_second_step_finish
        ),
    )


async def test_step_failure_skips_the_steps_built_on_the_failed_step_and_runs_the_others(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    let_the_second_step_finish = asyncio.Event()
    script_the_plan_and_the_second_step(fake_llm_provider, let_the_second_step_finish)
    for _ in range(ATTEMPTS_FOR_A_RATE_LIMIT):
        fake_llm_provider.queue_outcome_for_requests_containing(
            PYTHON_INSTRUCTION, LLMRateLimitedError("Too many requests")
        )
    fake_llm_provider.queue_outcomes(step_answer("JavaScript is the language of the web."))

    submission = await client.post("/tasks", json=TASK)
    task_id = submission.json()["task_id"]
    task_at_the_failure = await read_the_task_once_the_step_is(client, task_id, "step_1", "failed")
    let_the_second_step_finish.set()
    await wait_for_background_work()

    # The steps built on the failed step are skipped the moment it fails, while step 4,
    # which is not built on it, has not started yet.
    assert status_by_step_id(task_at_the_failure) == {
        "step_1": "failed",
        "step_2": "running",
        "step_3": "skipped",
        "step_4": "pending",
        "step_5": "skipped",
    }
    task = (await client.get(f"/tasks/{task_id}")).json()
    assert status_by_step_id(task) == {
        "step_1": "failed",
        "step_2": "completed",
        "step_3": "skipped",
        "step_4": "completed",
        "step_5": "skipped",
    }
    error_by_step_id = {entry["step_id"]: entry.get("error") for entry in task["execution_trace"]}
    assert error_by_step_id["step_3"] == SKIPPED_REASON
    assert error_by_step_id["step_5"] == SKIPPED_REASON
    # Step 1 was sent three times, steps 2 and 4 once each, and a skipped step never.
    assert step_calls_made(fake_llm_provider) == ATTEMPTS_FOR_A_RATE_LIMIT + 2
    assert task["status"] == "failed"
    assert task["error"] == (
        "Step 'step_1' failed. The agent call failed (LLMRateLimitedError): Too many requests"
    )
    # Neither the failed step nor a skipped step is counted as completed.
    assert task["progress"] == {"total_steps": 5, "completed_steps": 2, "current_step": None}


@pytest.mark.parametrize(
    ("error_of_the_first_step", "calls_of_the_first_step", "task_error"),
    [
        pytest.param(
            LLMRateLimitedError("Too many requests"),
            ATTEMPTS_FOR_A_RATE_LIMIT,
            "Step 'step_1' failed. The agent call failed (LLMRateLimitedError): Too many requests",
            id="a provider error, after its last attempt",
        ),
        pytest.param(
            RuntimeError("connection string postgres://user:password@db"),
            1,
            "Step 'step_1' failed. The step stopped on an unexpected error in the service.",
            id="an unexpected error, whose details stay out of the task",
        ),
    ],
)
async def test_step_failure_lets_running_steps_finish_starts_unconnected_steps_and_fails_the_task(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
    error_of_the_first_step: Exception,
    calls_of_the_first_step: int,
    task_error: str,
) -> None:
    let_the_second_step_finish = asyncio.Event()
    script_the_plan_and_the_second_step(fake_llm_provider, let_the_second_step_finish)
    for _ in range(calls_of_the_first_step):
        fake_llm_provider.queue_outcome_for_requests_containing(
            PYTHON_INSTRUCTION, error_of_the_first_step
        )
    fake_llm_provider.queue_outcomes(step_answer("JavaScript is the language of the web."))

    submission = await client.post("/tasks", json=TASK)
    task_id = submission.json()["task_id"]
    await read_the_task_once_the_step_is(client, task_id, "step_1", "failed")
    let_the_second_step_finish.set()
    await wait_for_background_work()

    task = (await client.get(f"/tasks/{task_id}")).json()
    assert task["status"] == "failed"
    assert task["error"] == task_error
    assert [step["status"] for step in task["plan"]["steps"]] == [
        "failed",
        "completed",
        "skipped",
        "completed",
        "skipped",
    ]
    calls_of_the_second_and_the_fourth_step = 2
    assert step_calls_made(fake_llm_provider) == (
        calls_of_the_second_and_the_fourth_step + calls_of_the_first_step
    )
    # The failed step is not counted as completed, and no step is running any more.
    assert task["progress"] == {"total_steps": 5, "completed_steps": 2, "current_step": None}
    # The step that was running beside the failed one finished, and its output is kept; so
    # is the output of the step that started after the failure.
    entry_by_step_id = {entry["step_id"]: entry for entry in task["execution_trace"]}
    assert entry_by_step_id["step_2"]["output"] == {
        "content": "JavaScript runs in every browser.",
        "sources": [],
        "confidence": 0.9,
    }
    assert entry_by_step_id["step_4"]["output"]["content"] == (
        "JavaScript is the language of the web."
    )
