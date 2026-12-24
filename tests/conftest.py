"""Shared pytest fixtures: a real PostgreSQL in a throwaway container and an API client."""

from collections.abc import AsyncIterator, Awaitable, Callable, Iterator

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from httpx import AsyncClient
from testcontainers.community.postgres import PostgresContainer

from app.adapters.llm.fake_provider import FakeLLMProvider
from tests.support import RecordedWaits, RunningService, running_service, settings_for_tests

POSTGRES_IMAGE = "postgres:17"
ALEMBIC_CONFIG_FILE = "alembic.ini"


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    """Starts one database for the whole test run and builds its schema with the migrations."""
    with PostgresContainer(POSTGRES_IMAGE, driver="asyncpg") as postgres:
        url = postgres.get_connection_url()
        alembic_config = Config(ALEMBIC_CONFIG_FILE)
        alembic_config.set_main_option("sqlalchemy.url", url)
        command.upgrade(alembic_config, "head")
        yield url


@pytest.fixture
def fake_llm_provider() -> FakeLLMProvider:
    """The provider the service under test calls. A test scripts it with `queue_outcomes`."""
    return FakeLLMProvider(outcomes=[])


@pytest.fixture
def waits_between_attempts() -> RecordedWaits:
    """The waits the service under test asked for before sending a failed LLM call again."""
    return RecordedWaits()


@pytest.fixture
async def service(
    database_url: str, fake_llm_provider: FakeLLMProvider, waits_between_attempts: RecordedWaits
) -> AsyncIterator[RunningService]:
    """The service, started around the fake provider and connected to the test database."""
    settings = settings_for_tests(database_url)
    async with running_service(settings, fake_llm_provider, waits_between_attempts) as service:
        yield service


@pytest.fixture
def application(service: RunningService) -> FastAPI:
    return service.application


@pytest.fixture
def client(service: RunningService) -> AsyncClient:
    """An HTTP client that calls the service in-process."""
    return service.client


@pytest.fixture
def wait_for_background_work(service: RunningService) -> Callable[[], Awaitable[None]]:
    """Call and await it to let the background work of every submitted task finish."""
    return service.wait_for_background_work
