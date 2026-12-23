"""Builds the application object."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.error_handlers import register_error_handlers
from app.infra.database import create_database_engine, create_session_factory
from app.routes import health, tasks
from app.settings import Settings

SERVICE_TITLE = "Agent Orchestration Platform"


def create_app(settings: Settings) -> FastAPI:
    engine = create_database_engine(settings.database_url)

    @asynccontextmanager
    async def lifespan(_application: FastAPI) -> AsyncGenerator[None]:
        yield
        await engine.dispose()

    application = FastAPI(title=SERVICE_TITLE, lifespan=lifespan)
    application.state.session_factory = create_session_factory(engine)
    register_error_handlers(application)
    application.include_router(health.router)
    application.include_router(tasks.router)
    return application
