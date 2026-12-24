"""Task submission and reading a task back, through the HTTP API."""

from collections.abc import Awaitable, Callable
from datetime import datetime
from uuid import UUID

import pytest
from httpx import AsyncClient

from app.adapters.llm.fake_provider import FakeLLMProvider
from tests.support import (
    ONE_STEP_PLAN_RESULT,
    ONE_STEP_PLAN_STEP_ANSWER,
    ONE_STEP_PLAN_STEPS,
    UNKNOWN_TASK_ID,
    planner_answer,
)

TASK_WITH_EVERY_FIELD = {
    "goal": "Write a comparison blog post about Python vs JavaScript for beginners",
    "constraints": {"max_words": 1500, "tone": "friendly", "include_code_examples": True},
    "output_format": "markdown",
}


@pytest.fixture(autouse=True)
def answers_for_the_submitted_task(fake_llm_provider: FakeLLMProvider) -> None:
    """Submitting a task starts the work on it, so every test here has the answers one task needs:
    a plan, the output of its one step and the result."""
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS), ONE_STEP_PLAN_STEP_ANSWER, ONE_STEP_PLAN_RESULT
    )


async def test_submitting_a_task_is_accepted_and_returns_its_id(client: AsyncClient) -> None:
    response = await client.post("/tasks", json=TASK_WITH_EVERY_FIELD)

    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "pending"
    assert UUID(body["task_id"]).version == 7


async def test_a_submitted_task_can_be_read_back(
    client: AsyncClient, wait_for_background_work: Callable[[], Awaitable[None]]
) -> None:
    submission = await client.post("/tasks", json=TASK_WITH_EVERY_FIELD)
    task_id = submission.json()["task_id"]
    await wait_for_background_work()

    response = await client.get(f"/tasks/{task_id}")

    assert response.status_code == 200
    body = response.json()
    assert body["task_id"] == task_id
    assert body["status"] == "completed"
    assert body["goal"] == TASK_WITH_EVERY_FIELD["goal"]
    assert body["constraints"] == TASK_WITH_EVERY_FIELD["constraints"]
    assert body["output_format"] == TASK_WITH_EVERY_FIELD["output_format"]
    created_at = datetime.fromisoformat(body["created_at"])
    assert created_at.tzinfo is not None
    assert datetime.fromisoformat(body["updated_at"]) > created_at


async def test_reading_an_unknown_task_returns_not_found(client: AsyncClient) -> None:
    response = await client.get(f"/tasks/{UNKNOWN_TASK_ID}")

    assert response.status_code == 404
    assert response.json() == {"detail": "Task not found"}


async def test_reading_a_task_with_a_malformed_id_is_rejected(client: AsyncClient) -> None:
    response = await client.get("/tasks/task_123")

    assert response.status_code == 422


@pytest.mark.parametrize(
    "invalid_body",
    [
        pytest.param({}, id="goal is missing"),
        pytest.param({"goal": "   "}, id="goal is blank"),
        pytest.param({"goal": "x" * 2001}, id="goal is longer than 2000 characters"),
        pytest.param(
            {"goal": "Write a post", "constraints": {"max_words": 0}}, id="max_words is zero"
        ),
        pytest.param(
            {"goal": "Write a post", "constraints": {"max_words": "many"}},
            id="max_words is not a number",
        ),
        pytest.param(
            {"goal": "Write a post", "constraints": {"max_words": True}},
            id="max_words is a boolean",
        ),
        pytest.param(
            {"goal": "Write a post", "constraints": {"max_words": 1.0}},
            id="max_words is a decimal number",
        ),
        pytest.param(
            {"goal": "Write a post", "constraints": {"max_words": "5"}},
            id="max_words is a number written as text",
        ),
        pytest.param(
            {"goal": "Write a post", "constraints": {"include_code_examples": "yes"}},
            id="include_code_examples is not a boolean",
        ),
        pytest.param({"goal": "Write a post", "output_format": "pdf"}, id="unknown output format"),
        pytest.param(
            {"goal": "Write a post", "deadline": "2027-01-01T00:00:00Z"},
            id="deadline is not supported",
        ),
    ],
)
async def test_an_invalid_submission_is_rejected(
    client: AsyncClient, invalid_body: dict[str, object]
) -> None:
    response = await client.post("/tasks", json=invalid_body)

    assert response.status_code == 422


async def test_a_goal_of_exactly_2000_characters_is_accepted(client: AsyncClient) -> None:
    response = await client.post("/tasks", json={"goal": "x" * 2000})

    assert response.status_code == 202


async def test_a_task_needs_only_a_goal(client: AsyncClient) -> None:
    submission = await client.post("/tasks", json={"goal": "Explain what a DAG is"})

    response = await client.get(f"/tasks/{submission.json()['task_id']}")

    assert submission.status_code == 202
    body = response.json()
    assert body["constraints"] == {}
    assert body["output_format"] == "markdown"


async def test_constraints_the_service_does_not_know_are_kept(client: AsyncClient) -> None:
    task_with_custom_constraint = {
        "goal": "Write a product announcement",
        "constraints": {"tone": "formal", "audience": "enterprise buyers"},
    }
    submission = await client.post("/tasks", json=task_with_custom_constraint)

    response = await client.get(f"/tasks/{submission.json()['task_id']}")

    assert response.json()["constraints"] == {"tone": "formal", "audience": "enterprise buyers"}
