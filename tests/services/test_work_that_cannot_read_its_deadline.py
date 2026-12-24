"""The first database read of the work on a task: when it fails, the task still ends."""

from collections.abc import Awaitable, Callable
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.llm.fake_provider import FakeLLMProvider
from app.models.task import Task
from app.services import task_service
from tests.support import submit_task

TASK = {"goal": "Explain what a DAG is"}


async def test_work_that_cannot_read_the_deadline_ends_the_task_as_failed(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    read_a_task = task_service.get_task
    reads: list[UUID] = []

    async def fail_the_first_read(session: AsyncSession, task_id: UUID) -> Task:
        reads.append(task_id)
        if len(reads) == 1:
            raise ConnectionError("connection string postgres://user:password@db")
        return await read_a_task(session, task_id)

    monkeypatch.setattr(task_service, "get_task", fail_the_first_read)

    task_id = await submit_task(client, TASK)
    await wait_for_background_work()

    task = (await client.get(f"/tasks/{task_id}")).json()
    assert task["status"] == "failed"
    assert task["error"] == "The work on the task stopped on an unexpected error in the service."
    assert fake_llm_provider.calls == []
