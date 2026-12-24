"""`GET /tasks/{id}/result` for a task that has no result: still running, failed, or unknown."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text

from app.adapters.llm.errors import LLMOverloadedError
from app.adapters.llm.fake_provider import FakeLLMProvider
from tests.support import (
    ONE_STEP_PLAN_RESULT,
    ONE_STEP_PLAN_STEP_ANSWER,
    ONE_STEP_PLAN_STEPS,
    PLANNER_INPUT_TOKENS,
    PLANNER_OUTPUT_TOKENS,
    STEP_INPUT_TOKENS,
    STEP_OUTPUT_TOKENS,
    SYNTHESIZER_INPUT_TOKENS,
    SYNTHESIZER_OUTPUT_TOKENS,
    UNKNOWN_TASK_ID,
    planner_answer,
    read_the_task_once_the_step_is,
    synthesizer_answer,
)

TASK = {"goal": "Explain what a DAG is"}


async def test_the_result_of_a_task_that_is_still_running_is_null_with_the_totals_so_far(
    client: AsyncClient, fake_llm_provider: FakeLLMProvider
) -> None:
    let_the_step_finish = asyncio.Event()
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS),
        replace(ONE_STEP_PLAN_STEP_ANSWER, held_until=let_the_step_finish),
    )
    submission = await client.post("/tasks", json=TASK)
    task_id = submission.json()["task_id"]
    await read_the_task_once_the_step_is(client, task_id, "step_1", "running")

    response = await client.get(f"/tasks/{task_id}/result")

    assert response.status_code == 200
    assert response.json() == {
        "task_id": task_id,
        "status": "executing",
        "result": None,
        "error": None,
        "execution_trace": [],
        "total_tokens": PLANNER_INPUT_TOKENS + PLANNER_OUTPUT_TOKENS,
        "total_input_tokens": PLANNER_INPUT_TOKENS,
        "total_output_tokens": PLANNER_OUTPUT_TOKENS,
        "total_time_ms": None,
    }


async def test_a_synthesizer_that_names_a_step_it_was_not_given_fails_the_task(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS),
        ONE_STEP_PLAN_STEP_ANSWER,
        synthesizer_answer(
            "A DAG is a graph with no cycles.",
            provenance=[{"step_id": "step_9", "contribution": "The definition."}],
        ),
    )

    submission = await client.post("/tasks", json=TASK)
    task_id = submission.json()["task_id"]
    await wait_for_background_work()

    body = (await client.get(f"/tasks/{task_id}/result")).json()
    assert body["status"] == "failed"
    assert body["result"] is None
    assert body["error"] == ("The synthesizer named steps whose outputs it was not given: step_9.")
    # The rejected synthesizer call was paid for, so it is in the totals.
    assert body["total_input_tokens"] == (
        PLANNER_INPUT_TOKENS + STEP_INPUT_TOKENS + SYNTHESIZER_INPUT_TOKENS
    )
    assert body["total_output_tokens"] == (
        PLANNER_OUTPUT_TOKENS + STEP_OUTPUT_TOKENS + SYNTHESIZER_OUTPUT_TOKENS
    )
    assert isinstance(body["total_time_ms"], int)


@pytest.mark.parametrize(
    "empty_content", [pytest.param("", id="empty"), pytest.param(" \n\t ", id="only whitespace")]
)
async def test_a_synthesizer_answer_with_no_content_fails_the_task_and_is_paid_for(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
    empty_content: str,
) -> None:
    answer_with_no_content = synthesizer_answer(empty_content, provenance=[])
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS), ONE_STEP_PLAN_STEP_ANSWER, answer_with_no_content
    )

    submission = await client.post("/tasks", json=TASK)
    await wait_for_background_work()

    body = (await client.get(f"/tasks/{submission.json()['task_id']}/result")).json()
    assert body["status"] == "failed"
    assert body["error"] == (
        "The synthesizer call failed (LLMInvalidAnswerError): "
        "The answer of the model does not fit what was asked for"
    )
    assert body["total_input_tokens"] == (
        PLANNER_INPUT_TOKENS + STEP_INPUT_TOKENS + SYNTHESIZER_INPUT_TOKENS
    )


async def test_a_provider_error_in_the_synthesizer_fails_the_task_and_keeps_the_steps(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    # An overload gets four attempts. A fifth call would find the result and complete the task.
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS),
        ONE_STEP_PLAN_STEP_ANSWER,
        *[LLMOverloadedError("Overloaded")] * 3,
        LLMOverloadedError("Still overloaded"),
        ONE_STEP_PLAN_RESULT,
    )

    submission = await client.post("/tasks", json=TASK)
    task_id = submission.json()["task_id"]
    await wait_for_background_work()

    task = (await client.get(f"/tasks/{task_id}")).json()
    assert task["status"] == "failed"
    assert task["error"] == "The synthesizer call failed (LLMOverloadedError): Still overloaded"
    assert [step["status"] for step in task["plan"]["steps"]] == ["completed"]
    planner_step_and_four_synthesizer_calls = 6
    assert len(fake_llm_provider.calls) == planner_step_and_four_synthesizer_calls
    body = (await client.get(f"/tasks/{task_id}/result")).json()
    assert body["result"] is None
    assert body["error"] == task["error"]


async def test_a_stored_result_is_not_returned_while_the_task_is_not_completed(
    application: FastAPI,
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
    # The API offers no way to reach this state on purpose. It is what a client's read sees
    # when the result is stored between its two queries, so the state is set up directly.
    async with application.state.session_factory.begin() as session:
        await session.execute(text("UPDATE tasks SET status = 'executing', finished_at = NULL"))

    body = (await client.get(f"/tasks/{task_id}/result")).json()

    assert body["status"] == "executing"
    assert body["result"] is None
    assert body["total_time_ms"] is None


async def test_the_result_of_an_unknown_task_returns_not_found(client: AsyncClient) -> None:
    response = await client.get(f"/tasks/{UNKNOWN_TASK_ID}/result")

    assert response.status_code == 404
    assert response.json() == {"detail": "Task not found"}
