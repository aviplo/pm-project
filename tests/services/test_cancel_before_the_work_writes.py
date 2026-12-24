"""A cancel that arrives before the work on a task has written anything: the task stays
cancelled, whenever the work gets to it."""

import logging
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.adapters.llm.fake_provider import FakeLLMProvider
from app.domain.task import OutputFormat, TaskConstraints
from app.errors import TaskAlreadyEndedError
from app.services import task_service


async def store_a_task_without_starting_its_work(application: FastAPI) -> UUID:
    """What a submission leaves behind in the moment before its work is registered."""
    async with application.state.session_factory.begin() as session:
        task = task_service.submit_task(
            session,
            goal="Explain what a DAG is",
            constraints=TaskConstraints(),
            output_format=OutputFormat.MARKDOWN,
            deadline_seconds=None,
        )
        return task.id


async def test_a_cancel_between_the_read_and_the_write_of_the_work_is_not_overwritten(
    application: FastAPI, client: AsyncClient
) -> None:
    task_id = await store_a_task_without_starting_its_work(application)

    async with application.state.session_factory() as session_of_the_work:
        # The work has read the task as `pending` and has not written yet. The session keeps
        # what it read only while something refers to it.
        task_the_work_read = await task_service.get_task(session_of_the_work, task_id)
        assert task_the_work_read.status == "pending"
        cancel_response = await client.post(f"/tasks/{task_id}/cancel")
        with pytest.raises(TaskAlreadyEndedError):
            await task_service.mark_as_planning(session_of_the_work, task_id)
        await session_of_the_work.commit()

    assert cancel_response.json()["status"] == "cancelled"
    assert (await client.get(f"/tasks/{task_id}")).json()["status"] == "cancelled"


async def test_work_that_starts_on_a_cancelled_task_stops_quietly(
    application: FastAPI,
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    caplog: pytest.LogCaptureFixture,
) -> None:
    task_id = await store_a_task_without_starting_its_work(application)
    cancel_response = await client.post(f"/tasks/{task_id}/cancel")
    task_runner = application.state.task_runner

    with caplog.at_level(logging.INFO):
        task_runner.start_work(task_id)
        await task_runner.wait_until_idle()

    assert cancel_response.status_code == 200
    task = (await client.get(f"/tasks/{task_id}")).json()
    assert task["status"] == "cancelled"
    assert task["error"] is None
    assert fake_llm_provider.calls == []
    assert [record for record in caplog.records if record.levelno >= logging.WARNING] == []
