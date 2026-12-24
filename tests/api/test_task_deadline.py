"""The deadline of a task: how it is sent, what is rejected and how it is shown."""

from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient

from app.adapters.llm.fake_provider import FakeLLMProvider
from tests.support import (
    ONE_STEP_PLAN_RESULT,
    ONE_STEP_PLAN_STEP_ANSWER,
    ONE_STEP_PLAN_STEPS,
    planner_answer,
    submit_task,
)

GOAL = "Compare Python and JavaScript"
FIVE_MINUTES_IN_SECONDS = 300
LONGEST_DEADLINE_IN_SECONDS = 86_400
DEADLINE_REJECTED_MESSAGE = (
    "deadline is a whole number of seconds, from 1 to 86400, counted from the submission"
)


async def test_a_deadline_in_seconds_is_shown_as_the_time_it_ends(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS), ONE_STEP_PLAN_STEP_ANSWER, ONE_STEP_PLAN_RESULT
    )

    task_id = await submit_task(client, {"goal": GOAL, "deadline": FIVE_MINUTES_IN_SECONDS})
    await wait_for_background_work()

    task = (await client.get(f"/tasks/{task_id}")).json()
    submitted_at = datetime.fromisoformat(task["created_at"])
    assert datetime.fromisoformat(task["deadline_at"]) == submitted_at + timedelta(minutes=5)
    assert task["status"] == "completed"


async def test_a_task_sent_without_a_deadline_has_none(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS), ONE_STEP_PLAN_STEP_ANSWER, ONE_STEP_PLAN_RESULT
    )

    task_id = await submit_task(client, {"goal": GOAL})
    await wait_for_background_work()

    task = (await client.get(f"/tasks/{task_id}")).json()
    assert task["deadline_at"] is None
    assert task["status"] == "completed"


@pytest.mark.parametrize(
    "deadline",
    [
        pytest.param(0, id="zero"),
        pytest.param(-5, id="negative"),
        pytest.param(1.5, id="a fraction of a second"),
        pytest.param(300.0, id="a whole number written as a decimal"),
        pytest.param("300", id="a number in a string"),
        pytest.param("2027-01-01T00:00:00Z", id="an absolute time"),
        pytest.param(True, id="a boolean"),
        pytest.param(LONGEST_DEADLINE_IN_SECONDS + 1, id="longer than a day"),
    ],
)
async def test_a_deadline_that_is_not_a_number_of_seconds_is_rejected(
    client: AsyncClient, deadline: Any
) -> None:
    response = await client.post("/tasks", json={"goal": GOAL, "deadline": deadline})

    assert response.status_code == 422
    assert DEADLINE_REJECTED_MESSAGE in response.json()["detail"][0]["msg"]


async def test_a_deadline_of_null_means_no_deadline(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS), ONE_STEP_PLAN_STEP_ANSWER, ONE_STEP_PLAN_RESULT
    )

    response = await client.post("/tasks", json={"goal": GOAL, "deadline": None})
    await wait_for_background_work()

    assert response.status_code == 202
    task = (await client.get(f"/tasks/{response.json()['task_id']}")).json()
    assert task["deadline_at"] is None
    assert task["status"] == "completed"


async def test_the_longest_deadline_is_accepted(
    client: AsyncClient, fake_llm_provider: FakeLLMProvider
) -> None:
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS), ONE_STEP_PLAN_STEP_ANSWER, ONE_STEP_PLAN_RESULT
    )

    response = await client.post(
        "/tasks", json={"goal": GOAL, "deadline": LONGEST_DEADLINE_IN_SECONDS}
    )

    assert response.status_code == 202
