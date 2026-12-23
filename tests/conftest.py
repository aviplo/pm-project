"""Shared pytest fixtures: a real PostgreSQL in a throwaway container and an API client."""

from collections.abc import AsyncIterator, Iterator

import pytest
from alembic import command
from alembic.config import Config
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
async def client(database_url: str) -> AsyncIterator[AsyncClient]:
    """An HTTP client for the app. Every table is emptied when the test ends."""
    application = create_app(Settings(database_url=SecretStr(database_url)))
    transport = ASGITransport(app=application)
    async with application.router.lifespan_context(application):
        async with AsyncClient(transport=transport, base_url="http://test") as http_client:
            yield http_client
        await _empty_all_tables(application.state.session_factory)


async def _empty_all_tables(session_factory: async_sessionmaker[AsyncSession]) -> None:
    table_names = ", ".join(table.name for table in Base.metadata.sorted_tables)
    async with session_factory() as session:
        await session.execute(text(f"TRUNCATE TABLE {table_names}"))
        await session.commit()
