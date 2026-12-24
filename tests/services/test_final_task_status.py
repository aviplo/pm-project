"""A final task status never changes: the task service refuses every write on such a task."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.llm.errors import LLMCallRejectedError
from app.adapters.llm.fake_provider import FakeLLMProvider
from app.errors import TaskAlreadyEndedError
from app.services import task_service
from tests.support import (
    ONE_STEP_PLAN_RESULT,
    ONE_STEP_PLAN_STEP_ANSWER,
    ONE_STEP_PLAN_STEPS,
    planner_answer,
    wait_until_the_provider_has_been_called,
)

TASK = {"goal": "Explain what a DAG is"}

type StatusChange = Callable[[AsyncSession, UUID], Awaitable[object]]


async def mark_as_failed_for_a_test(session: AsyncSession, task_id: UUID) -> None:
    await task_service.mark_as_failed(session, task_id, reason="A later failure.")


EVERY_STATUS_CHANGE: list[StatusChange] = [
    task_service.mark_as_planning,
    task_service.mark_as_executing,
    task_service.mark_as_completed,
    task_service.mark_as_cancelled,
    mark_as_failed_for_a_test,
]


async def changes_refused(application: FastAPI, task_id: str) -> int:
    """How many of the status changes the service refused for that task."""
    refused = 0
    for change_status in EVERY_STATUS_CHANGE:
        async with application.state.session_factory() as session:
            with pytest.raises(TaskAlreadyEndedError):
                await change_status(session, UUID(task_id))
            refused += 1
    return refused


async def test_no_status_change_is_written_on_a_completed_task(
    application: FastAPI,
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS), ONE_STEP_PLAN_STEP_ANSWER, ONE_STEP_PLAN_RESULT
    )
    task_id = (await client.post("/tasks", json=TASK)).json()["task_id"]
    await wait_for_background_work()
    task_before = (await client.get(f"/tasks/{task_id}")).json()

    assert await changes_refused(application, task_id) == len(EVERY_STATUS_CHANGE)

    assert task_before["status"] == "completed"
    assert (await client.get(f"/tasks/{task_id}")).json() == task_before


async def test_no_status_change_is_written_on_a_failed_task(
    application: FastAPI,
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(LLMCallRejectedError("The request was rejected"))
    task_id = (await client.post("/tasks", json=TASK)).json()["task_id"]
    await wait_for_background_work()
    task_before = (await client.get(f"/tasks/{task_id}")).json()

    assert await changes_refused(application, task_id) == len(EVERY_STATUS_CHANGE)

    assert task_before["status"] == "failed"
    assert (await client.get(f"/tasks/{task_id}")).json() == task_before


async def test_no_status_change_is_written_on_a_cancelled_task(
    application: FastAPI,
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
) -> None:
    # The planner call is never answered, so the task is cancelled while it is planning.
    fake_llm_provider.queue_outcomes(
        replace(planner_answer(ONE_STEP_PLAN_STEPS), held_until=asyncio.Event())
    )
    task_id = (await client.post("/tasks", json=TASK)).json()["task_id"]
    await wait_until_the_provider_has_been_called(fake_llm_provider)
    await client.post(f"/tasks/{task_id}/cancel")
    task_before = (await client.get(f"/tasks/{task_id}")).json()

    assert await changes_refused(application, task_id) == len(EVERY_STATUS_CHANGE)

    assert task_before["status"] == "cancelled"
    assert (await client.get(f"/tasks/{task_id}")).json() == task_before
