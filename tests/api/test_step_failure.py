"""A step that fails: what happens to the other steps and to the task."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Any

import pytest
from httpx import AsyncClient

from app.adapters.llm.errors import LLMRateLimitedError
from app.adapters.llm.fake_provider import FakeLLMProvider
from tests.support import planner_answer, read_the_task_once_the_step_is, step_answer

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


@pytest.mark.parametrize(
    ("error_of_the_first_step", "calls_of_the_first_step", "task_error"),
    [
        pytest.param(
            LLMRateLimitedError("Too many requests"),
            3,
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
async def test_step_failure_lets_running_steps_finish_starts_no_new_step_and_fails_the_task(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
    error_of_the_first_step: Exception,
    calls_of_the_first_step: int,
    task_error: str,
) -> None:
    # Step 2 is held open until step 1 is seen as failed, so it is running at the failure.
    let_the_second_step_finish = asyncio.Event()
    fake_llm_provider.queue_outcomes(planner_answer(PLAN_STEPS))
    for _ in range(calls_of_the_first_step):
        fake_llm_provider.queue_outcome_for_requests_containing(
            PYTHON_INSTRUCTION, error_of_the_first_step
        )
    fake_llm_provider.queue_outcome_for_requests_containing(
        JAVASCRIPT_INSTRUCTION,
        replace(
            step_answer("JavaScript runs in every browser."), held_until=let_the_second_step_finish
        ),
    )

    submission = await client.post("/tasks", json=TASK)
    task_id = submission.json()["task_id"]
    await read_the_task_once_the_step_is(client, task_id, "step_1", "failed")
    let_the_second_step_finish.set()
    await wait_for_background_work()

    task = (await client.get(f"/tasks/{task_id}")).json()
    assert task["status"] == "failed"
    assert task["error"] == task_error
    assert [step["status"] for step in task["plan"]["steps"]] == ["failed", "completed", "pending"]
    planner_call_and_call_of_the_second_step = 2
    assert len(fake_llm_provider.calls) == (
        planner_call_and_call_of_the_second_step + calls_of_the_first_step
    )
    # The failed step is not counted as completed, and no step is running any more.
    assert task["progress"] == {"total_steps": 3, "completed_steps": 1, "current_step": None}
    # The step that was running beside the failed one finished, and its output is kept.
    entry_by_step_id = {entry["step_id"]: entry for entry in task["execution_trace"]}
    assert entry_by_step_id["step_2"]["output"] == {
        "content": "JavaScript runs in every browser.",
        "sources": [],
        "confidence": 0.9,
    }
