"""Cancelling a task that is unknown or has already ended: what is refused and what repeats."""

from collections.abc import Awaitable, Callable

from httpx import AsyncClient

from app.adapters.llm.errors import LLMCallRejectedError
from app.adapters.llm.fake_provider import FakeLLMProvider
from tests.support import (
    LLM_CALLS_OF_A_ONE_STEP_TASK,
    ONE_STEP_PLAN_RESULT,
    ONE_STEP_PLAN_STEP_ANSWER,
    ONE_STEP_PLAN_STEPS,
    UNKNOWN_TASK_ID,
    held_for_ever,
    planner_answer,
    submit_task,
    wait_until_the_provider_has_been_called,
)

TASK = {"goal": "Explain what a DAG is"}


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
    task_id = await submit_task(client, TASK)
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
    task_id = await submit_task(client, TASK)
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
        held_for_ever(ONE_STEP_PLAN_RESULT),
    )
    task_id = await submit_task(client, TASK)
    await wait_until_the_provider_has_been_called(fake_llm_provider, LLM_CALLS_OF_A_ONE_STEP_TASK)
    first_response = await client.post(f"/tasks/{task_id}/cancel")
    task_after_the_first_cancel = (await client.get(f"/tasks/{task_id}")).json()

    second_response = await client.post(f"/tasks/{task_id}/cancel")

    assert second_response.status_code == 200
    assert second_response.json() == first_response.json()
    assert second_response.json()["status"] == "cancelled"
    # Nothing was written the second time, not even the time of the last change.
    assert (await client.get(f"/tasks/{task_id}")).json() == task_after_the_first_cancel
