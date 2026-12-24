"""Planning: a submitted task gets a plan in the background, shown on the task."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.adapters.llm.fake_provider import FakeLLMProvider
from app.errors import TaskAlreadyRunningError
from tests.support import planner_answer

BLOG_POST_TASK = {
    "goal": "Write a blog post comparing Python and JavaScript for beginners",
    "constraints": {"max_words": 1500, "tone": "friendly"},
}
# The example plan of the assignment.
BLOG_POST_PLAN_STEPS: list[dict[str, Any]] = [
    {
        "id": "step_1",
        "agent": "research",
        "action": "search",
        "input": "Python advantages for beginners",
        "dependencies": [],
    },
    {
        "id": "step_2",
        "agent": "research",
        "action": "search",
        "input": "JavaScript advantages for beginners",
        "dependencies": [],
    },
    {
        "id": "step_3",
        "agent": "analysis",
        "action": "compare",
        "input": "Compare research findings",
        "dependencies": ["step_1", "step_2"],
    },
    {
        "id": "step_4",
        "agent": "code",
        "action": "generate",
        "input": "Simple code examples in both languages",
        "dependencies": [],
    },
    {
        "id": "step_5",
        "agent": "writing",
        "action": "compose",
        "input": "Write blog post from analysis and examples",
        "dependencies": ["step_3", "step_4"],
    },
]


NEVER_ENDING_PLANNER_ANSWER = replace(planner_answer(BLOG_POST_PLAN_STEPS), delay_seconds=3600)


async def test_a_submitted_task_gets_the_plan_of_the_planner(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(planner_answer(BLOG_POST_PLAN_STEPS))

    submission = await client.post("/tasks", json=BLOG_POST_TASK)
    await wait_for_background_work()

    task = (await client.get(f"/tasks/{submission.json()['task_id']}")).json()
    assert task["status"] == "planning"
    assert task["plan"] == {
        "steps": [{**step, "status": "pending"} for step in BLOG_POST_PLAN_STEPS],
        "parallel_groups": [["step_1", "step_2", "step_4"], ["step_3"], ["step_5"]],
    }


async def test_a_task_is_accepted_as_pending_without_waiting_for_the_planner(
    client: AsyncClient, fake_llm_provider: FakeLLMProvider
) -> None:
    fake_llm_provider.queue_outcomes(NEVER_ENDING_PLANNER_ANSWER)

    submission = await client.post("/tasks", json=BLOG_POST_TASK)

    assert submission.status_code == 202
    assert submission.json()["status"] == "pending"


async def test_a_task_is_planning_with_no_plan_while_the_planner_is_working(
    client: AsyncClient, fake_llm_provider: FakeLLMProvider
) -> None:
    fake_llm_provider.queue_outcomes(NEVER_ENDING_PLANNER_ANSWER)
    submission = await client.post("/tasks", json=BLOG_POST_TASK)
    await wait_until_the_planner_is_called(fake_llm_provider)

    task = (await client.get(f"/tasks/{submission.json()['task_id']}")).json()

    assert task["status"] == "planning"
    assert task["plan"] is None


async def test_the_planner_receives_the_goal_the_constraints_and_every_agent(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(planner_answer(BLOG_POST_PLAN_STEPS))

    await client.post("/tasks", json=BLOG_POST_TASK)
    await wait_for_background_work()

    assert (
        fake_llm_provider.calls[0].user_prompt
        == """\
<goal>
Write a blog post comparing Python and JavaScript for beginners
</goal>

<constraints>
{"max_words":1500,"tone":"friendly"}
</constraints>

<agents>
- research: search, summarize
- writing: compose, edit, format
- analysis: analyze, compare, identify_patterns
- code: generate, explain, debug
</agents>"""
    )


async def test_a_plan_longer_than_the_step_limit_is_rejected(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    eleven_steps = [
        {
            "id": f"step_{number}",
            "agent": "research",
            "action": "search",
            "input": f"Research topic {number}",
            "dependencies": [],
        }
        for number in range(1, 12)
    ]
    fake_llm_provider.queue_outcomes(*[planner_answer(eleven_steps)] * 3)

    submission = await client.post("/tasks", json=BLOG_POST_TASK)
    await wait_for_background_work()

    task = (await client.get(f"/tasks/{submission.json()['task_id']}")).json()
    assert task["plan"] is None
    assert task["error"] == (
        "The planner did not produce a valid plan in 3 attempts. "
        "Problems of the last plan: The plan has 11 steps, and the limit is 10."
    )


async def test_text_that_is_not_english_reaches_the_planner_as_it_was_written(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(planner_answer(BLOG_POST_PLAN_STEPS))

    await client.post(
        "/tasks", json={"goal": "Écrire un article", "constraints": {"tone": "ידידותי"}}
    )
    await wait_for_background_work()

    assert '{"tone":"ידידותי"}' in fake_llm_provider.calls[0].user_prompt


async def test_planning_one_task_twice_at_the_same_time_is_refused(
    application: FastAPI, client: AsyncClient, fake_llm_provider: FakeLLMProvider
) -> None:
    fake_llm_provider.queue_outcomes(NEVER_ENDING_PLANNER_ANSWER)
    submission = await client.post("/tasks", json=BLOG_POST_TASK)
    task_id = UUID(submission.json()["task_id"])

    with pytest.raises(TaskAlreadyRunningError):
        application.state.task_runner.start_planning(task_id)


async def wait_until_the_planner_is_called(fake_llm_provider: FakeLLMProvider) -> None:
    while not fake_llm_provider.calls:
        await asyncio.sleep(0)
