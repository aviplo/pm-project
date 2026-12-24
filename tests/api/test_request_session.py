"""The database session of a request: what a request stores when it fails part-way."""

from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.dependencies import SessionDependency
from app.domain.task import OutputFormat, TaskConstraints
from app.services import task_service


class FailureAfterStoringError(Exception):
    """Raised by the test route once it has stored a task."""


async def test_a_request_that_fails_after_storing_a_task_leaves_nothing_behind(
    application: FastAPI, client: AsyncClient
) -> None:
    stored_task_ids: list[UUID] = []

    @application.post("/tasks-then-failure")
    async def store_a_task_then_fail(session: SessionDependency) -> None:
        task = task_service.submit_task(
            session,
            goal="Write a post",
            constraints=TaskConstraints(),
            output_format=OutputFormat.MARKDOWN,
            deadline_seconds=None,
        )
        # Sent to the database inside the open transaction, so only a rollback removes it.
        await session.flush()
        stored_task_ids.append(task.id)
        raise FailureAfterStoringError

    with pytest.raises(FailureAfterStoringError):
        await client.post("/tasks-then-failure")

    response = await client.get(f"/tasks/{stored_task_ids[0]}")
    assert response.status_code == 404
