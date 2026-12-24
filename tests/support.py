"""Helpers shared by the API tests: a running service around a fake LLM provider, and plans."""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import text

from app.adapters.llm.fake_provider import ScriptedAnswer
from app.adapters.llm.provider import LLMProvider
from app.app import create_app
from app.models.base import Base
from app.settings import Settings

# Any value that is not empty: with an empty key the service plans nothing.
API_KEY_OF_THE_TESTS = "api-key-of-the-tests"
ONE_STEP_PLAN_STEPS: list[dict[str, Any]] = [
    {
        "id": "step_1",
        "agent": "writing",
        "action": "compose",
        "input": "Write the text the goal asks for.",
        "dependencies": [],
    }
]


def planner_answer(steps: list[dict[str, Any]]) -> ScriptedAnswer:
    """What the planner "wrote": a plan with the given steps."""
    return ScriptedAnswer(content={"steps": steps}, input_tokens=2100, output_tokens=450)


def settings_for_tests(database_url: str, **overrides: Any) -> Settings:
    """Settings for the test database, with an API key unless the test overrides it."""
    values: dict[str, Any] = {
        "database_url": SecretStr(database_url),
        "anthropic_api_key": SecretStr(API_KEY_OF_THE_TESTS),
        **overrides,
    }
    return Settings(**values)


@dataclass(frozen=True)
class RunningService:
    application: FastAPI
    client: AsyncClient

    async def wait_for_background_work(self) -> None:
        """Returns when the planning of every submitted task has finished."""
        await self.application.state.task_runner.wait_until_idle()


@asynccontextmanager
async def running_service(
    settings: Settings, llm_provider: LLMProvider
) -> AsyncIterator[RunningService]:
    """Starts the app in-process around the given provider. Every table is emptied afterwards."""
    async with running_service_built_by(settings, lambda _settings: llm_provider) as service:
        yield service


@asynccontextmanager
async def running_service_built_by(
    settings: Settings, build_llm_provider: Callable[[Settings], LLMProvider]
) -> AsyncIterator[RunningService]:
    """Like `running_service`, for a test that needs the app to build its own provider."""
    application = create_app(settings, build_llm_provider)
    transport = ASGITransport(app=application)
    async with (
        application.router.lifespan_context(application),
        AsyncClient(transport=transport, base_url="http://test") as client,
    ):
        yield RunningService(application, client)
        # Stopped before the tables are emptied, so no background work writes into them after.
        await application.state.task_runner.stop()
        await _empty_all_tables(application)


async def _empty_all_tables(application: FastAPI) -> None:
    table_names = ", ".join(table.name for table in Base.metadata.sorted_tables)
    async with application.state.session_factory() as session:
        await session.execute(text(f"TRUNCATE TABLE {table_names}"))
        await session.commit()
