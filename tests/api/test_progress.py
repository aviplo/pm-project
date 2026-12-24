"""Progress: how far a task is, shown on the task while it runs and after."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Any

from httpx import AsyncClient

from app.adapters.llm.fake_provider import FakeLLMProvider
from tests.support import (
    ONE_STEP_PLAN_RESULT,
    ONE_STEP_PLAN_STEP_ANSWER,
    ONE_STEP_PLAN_STEPS,
    planner_answer,
    read_the_task_once_the_step_is,
    step_answer,
)

TASK = {"goal": "Show a beginner what Python looks like"}
FACTS_INSTRUCTION = "Gather the facts about Python."
EXAMPLE_INSTRUCTION = "Write a hello world example in Python."
TEXT_INSTRUCTION = "Describe Python from the facts."
# Step 1 is first in the plan but starts last: it waits for step 3. Step 2 waits for nothing.
PLAN_STEPS: list[dict[str, Any]] = [
    {
        "id": "step_1",
        "agent": "writing",
        "action": "compose",
        "input": TEXT_INSTRUCTION,
        "dependencies": ["step_3"],
    },
    {
        "id": "step_2",
        "agent": "code",
        "action": "generate",
        "input": EXAMPLE_INSTRUCTION,
        "dependencies": [],
    },
    {
        "id": "step_3",
        "agent": "research",
        "action": "search",
        "input": FACTS_INSTRUCTION,
        "dependencies": [],
    },
]
NEVER_ENDING_PLANNER_ANSWER = replace(planner_answer(PLAN_STEPS), delay_seconds=3600)


async def test_a_task_has_no_progress_and_an_empty_trace_until_it_has_a_plan(
    client: AsyncClient, fake_llm_provider: FakeLLMProvider
) -> None:
    fake_llm_provider.queue_outcomes(NEVER_ENDING_PLANNER_ANSWER)
    submission = await client.post("/tasks", json=TASK)

    task = (await client.get(f"/tasks/{submission.json()['task_id']}")).json()

    assert task["plan"] is None
    assert task["progress"] is None
    assert task["execution_trace"] == []


async def test_progress_counts_the_completed_steps_and_names_the_step_that_is_running(
    client: AsyncClient, fake_llm_provider: FakeLLMProvider
) -> None:
    never_let_go = asyncio.Event()
    fake_llm_provider.queue_outcomes(planner_answer(PLAN_STEPS))
    fake_llm_provider.queue_outcome_for_requests_containing(
        EXAMPLE_INSTRUCTION, replace(step_answer("print('hi')"), held_until=never_let_go)
    )
    fake_llm_provider.queue_outcome_for_requests_containing(
        FACTS_INSTRUCTION, replace(step_answer("Python is readable."), held_until=never_let_go)
    )
    submission = await client.post("/tasks", json=TASK)
    task_id = submission.json()["task_id"]

    # The two steps start in no fixed order, and both stay running, so wait for each of them.
    await read_the_task_once_the_step_is(client, task_id, "step_2", "running")
    task = await read_the_task_once_the_step_is(client, task_id, "step_3", "running")

    # Steps 2 and 3 are running, and step 2 comes first in the plan.
    assert task["progress"] == {"total_steps": 3, "completed_steps": 0, "current_step": "step_2"}


async def test_the_current_step_is_the_first_running_step_of_the_plan_not_the_first_to_start(
    client: AsyncClient, fake_llm_provider: FakeLLMProvider
) -> None:
    never_let_go = asyncio.Event()
    fake_llm_provider.queue_outcomes(planner_answer(PLAN_STEPS))
    fake_llm_provider.queue_outcome_for_requests_containing(
        EXAMPLE_INSTRUCTION, replace(step_answer("print('hi')"), held_until=never_let_go)
    )
    fake_llm_provider.queue_outcome_for_requests_containing(
        FACTS_INSTRUCTION, step_answer("Python is readable.")
    )
    fake_llm_provider.queue_outcome_for_requests_containing(
        TEXT_INSTRUCTION, replace(step_answer("Python is easy."), held_until=never_let_go)
    )
    submission = await client.post("/tasks", json=TASK)
    task_id = submission.json()["task_id"]

    # Step 1 starts only after step 3 has completed, while step 2 has been running all along.
    task = await read_the_task_once_the_step_is(client, task_id, "step_1", "running")

    assert task["progress"] == {"total_steps": 3, "completed_steps": 1, "current_step": "step_1"}


async def test_progress_after_every_step_has_completed_names_no_current_step(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS), ONE_STEP_PLAN_STEP_ANSWER, ONE_STEP_PLAN_RESULT
    )
    submission = await client.post("/tasks", json=TASK)
    await wait_for_background_work()

    task = (await client.get(f"/tasks/{submission.json()['task_id']}")).json()

    assert task["progress"] == {"total_steps": 1, "completed_steps": 1, "current_step": None}
