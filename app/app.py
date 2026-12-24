"""Builds the application object."""

from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.adapters.llm.limited_provider import limit_llm_calls
from app.adapters.llm.provider import LLMProvider
from app.agents.registry import AgentRegistry
from app.error_handlers import register_error_handlers
from app.infra.database import create_database_engine, create_session_factory
from app.routes import agents, health, tasks
from app.services.execution import ExecutionService
from app.services.planning_service import PlanningService
from app.services.task_runner import TaskRunner
from app.services.task_work import TaskWork
from app.settings import Settings

SERVICE_TITLE = "Agent Orchestration Platform"


def create_app(
    settings: Settings, build_llm_provider: Callable[[Settings], LLMProvider]
) -> FastAPI:
    """Builds the app. Each time it starts, it builds its LLM provider with the given function."""
    engine = create_database_engine(settings.database_url)
    session_factory = create_session_factory(engine)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncGenerator[None]:
        # Built here and not above: the limit on simultaneous calls belongs to the event
        # loop that is running now, and the provider is closed when this start ends.
        limited_provider = limit_llm_calls(build_llm_provider(settings), settings)
        planning_service = PlanningService(
            session_factory, limited_provider, settings.max_plan_steps
        )
        execution_service = ExecutionService(session_factory, AgentRegistry(limited_provider))
        task_runner = TaskRunner(TaskWork(session_factory, planning_service, execution_service))
        application.state.task_runner = task_runner
        yield
        await task_runner.stop()
        await limited_provider.aclose()
        await engine.dispose()

    application = FastAPI(title=SERVICE_TITLE, lifespan=lifespan)
    application.state.session_factory = session_factory
    application.state.settings = settings
    register_error_handlers(application)
    application.include_router(agents.router)
    application.include_router(health.router)
    application.include_router(tasks.router)
    return application
