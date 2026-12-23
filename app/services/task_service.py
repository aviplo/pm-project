"""The task use cases: submit a task and read it back."""

from datetime import UTC, datetime
from uuid import UUID, uuid7

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.task import TaskStatus
from app.errors import TaskNotFoundError
from app.models.task import Task
from app.repositories import task_repository
from app.schemas.task import TaskSubmission


def submit_task(session: AsyncSession, submission: TaskSubmission) -> Task:
    submitted_at = datetime.now(UTC)
    task = Task(
        # UUIDv7 ids sort by creation time and cannot be guessed from one another.
        id=uuid7(),
        goal=submission.goal,
        constraints=submission.constraints.model_dump(exclude_unset=True),
        output_format=submission.output_format,
        status=TaskStatus.PENDING,
        created_at=submitted_at,
        updated_at=submitted_at,
    )
    task_repository.add_task(session, task)
    return task


async def get_task(session: AsyncSession, task_id: UUID) -> Task:
    task = await task_repository.find_task(session, task_id)
    if task is None:
        raise TaskNotFoundError(task_id)
    return task
