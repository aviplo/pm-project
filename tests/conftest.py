"""Shared pytest fixtures: a real PostgreSQL in a throwaway container and an API client."""

from collections.abc import AsyncIterator, Iterator

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from testcontainers.community.postgres import PostgresContainer

from app.app import create_app
from app.models.base import Base
from app.settings import Settings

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
async def application(database_url: str) -> AsyncIterator[FastAPI]:
    """The app, started and connected to the test database. Every table is emptied afterwards."""
    started_application = create_app(Settings(database_url=SecretStr(database_url)))
    async with started_application.router.lifespan_context(started_application):
        yield started_application
        await _empty_all_tables(started_application.state.session_factory)


@pytest.fixture
async def client(application: FastAPI) -> AsyncIterator[AsyncClient]:
    """An HTTP client that calls the app in-process."""
    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        yield http_client


async def _empty_all_tables(session_factory: async_sessionmaker[AsyncSession]) -> None:
    table_names = ", ".join(table.name for table in Base.metadata.sorted_tables)
    async with session_factory() as session:
        await session.execute(text(f"TRUNCATE TABLE {table_names}"))
        await session.commit()
