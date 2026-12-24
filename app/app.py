"""Builds the application object."""

import asyncio
import logging
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.adapters.llm.limited_provider import limit_llm_calls
from app.adapters.llm.provider import LLMProvider
from app.agents.registry import AgentRegistry
from app.error_handlers import register_error_handlers
from app.infra.database import create_database_engine, create_session_factory
from app.routes import agents, health, tasks
from app.services import recovery_service
from app.services.execution import ExecutionService
from app.services.planning_service import PlanningService
from app.services.recorded_llm_calls import RecordedLLMCalls
from app.services.retried_calls import RetriedCalls, Wait
from app.services.summary_service import SummaryService
from app.services.synthesis_service import SynthesisService
from app.services.task_runner import TaskRunner
from app.services.task_work import TaskWork
from app.settings import Settings

SERVICE_TITLE = "Agent Orchestration Platform"
SERVICE_DESCRIPTION = (
    "Plans a task into steps, runs each step with a specialised agent "
    "and writes one result with a trace of who produced what."
)

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings,
    build_llm_provider: Callable[[Settings], LLMProvider],
    wait_between_attempts: Wait = asyncio.sleep,
) -> FastAPI:
    """Builds the app. Each time it starts, it builds its LLM provider with the given function.

    `wait_between_attempts` is how the service waits before it sends a failed LLM call
    again. Tests pass one that returns at once.
    """
    engine = create_database_engine(settings.database_url)
    session_factory = create_session_factory(engine)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncGenerator[None]:
        # Before anything else, and with no handling of its errors: a server that cannot
        # tell which tasks it cut off must not start and take new ones.
        _log_the_start(settings)
        async with session_factory.begin() as session:
            await recovery_service.fail_the_tasks_a_restart_cut_off(session)
        # Built here and not above: the limit on simultaneous calls belongs to the event
        # loop that is running now, and the provider is closed when this start ends.
        limited_provider = limit_llm_calls(build_llm_provider(settings), settings)
        retried_calls = RetriedCalls(wait_between_attempts)
        llm_calls = RecordedLLMCalls(session_factory, limited_provider, retried_calls)
        task_work = TaskWork(
            session_factory,
            PlanningService(session_factory, llm_calls, settings.max_plan_steps),
            ExecutionService(
                session_factory,
                AgentRegistry(limited_provider),
                retried_calls,
                SummaryService(llm_calls, settings.summary_threshold_characters),
            ),
            SynthesisService(session_factory, llm_calls),
        )
        task_runner = TaskRunner(task_work)
        application.state.task_runner = task_runner
        yield
        await task_runner.stop()
        await limited_provider.aclose()
        await engine.dispose()

    application = FastAPI(title=SERVICE_TITLE, description=SERVICE_DESCRIPTION, lifespan=lifespan)
    application.state.session_factory = session_factory
    application.state.settings = settings
    register_error_handlers(application)
    application.include_router(agents.router)
    application.include_router(health.router)
    application.include_router(tasks.router)
    return application


def _log_the_start(settings: Settings) -> None:
    logger.info(
        "The service is starting (model %s, LLM calls at once %d, seconds per call %g)",
        settings.llm_model,
        settings.llm_max_concurrent_calls,
        settings.llm_call_timeout_seconds,
    )
    if not settings.has_llm_api_key:
        logger.warning("ANTHROPIC_API_KEY is not set: every task will fail at planning")
