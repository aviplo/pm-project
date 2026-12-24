"""What a route can ask FastAPI to hand it.

Each provider reads from `app.state`, which is untyped, so each one states the type of what
it reads. `create_app` and the app's lifespan are what set those values.
"""

from collections.abc import AsyncIterator, Callable
from typing import Annotated
from uuid import UUID

from fastapi import BackgroundTasks, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.services.task_runner import TaskRunner
from app.settings import Settings


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """One session per request: committed when the route succeeds, rolled back when it raises."""
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    async with session_factory.begin() as session:
        yield session


# The "function" scope commits before the response is sent, so a client that reads a task
# right after submitting it always finds it.
SessionDependency = Annotated[AsyncSession, Depends(get_session, scope="function")]


def get_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


SettingsDependency = Annotated[Settings, Depends(get_settings)]


def get_task_runner(request: Request) -> TaskRunner:
    task_runner: TaskRunner = request.app.state.task_runner
    return task_runner


TaskRunnerDependency = Annotated[TaskRunner, Depends(get_task_runner)]


def get_work_starter(
    background_tasks: BackgroundTasks, task_runner: TaskRunnerDependency
) -> Callable[[UUID], None]:
    """A function that has the work on a task start once this request has committed."""

    async def start_work(task_id: UUID) -> None:
        # Async so that FastAPI runs it on the event loop; it would run a plain function
        # in a worker thread, where no asyncio task can be created.
        task_runner.start_work(task_id)

    def start_work_after_the_request(task_id: UUID) -> None:
        # A background task runs only after the request has committed, so the work
        # never looks for a task that is not stored yet.
        background_tasks.add_task(start_work, task_id)

    return start_work_after_the_request


WorkStarterDependency = Annotated[Callable[[UUID], None], Depends(get_work_starter)]
