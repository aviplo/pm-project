"""Builds the application object."""

from fastapi import FastAPI

from app.routes import health

SERVICE_TITLE = "Agent Orchestration Platform"


def create_app() -> FastAPI:
    application = FastAPI(title=SERVICE_TITLE)
    application.include_router(health.router)
    return application
