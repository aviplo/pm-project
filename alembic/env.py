"""Runs the migrations against the database the application settings point at."""

import asyncio

from alembic import context
from pydantic import SecretStr
from sqlalchemy import Connection

from app.infra.database import create_database_engine
from app.models.base import Base
from app.settings import Settings


def run_migrations() -> None:
    asyncio.run(_run_migrations_on_a_connection())


async def _run_migrations_on_a_connection() -> None:
    engine = create_database_engine(_database_url())
    async with engine.connect() as connection:
        await connection.run_sync(_migrate)
    await engine.dispose()


def _database_url() -> SecretStr:
    # A caller that runs Alembic from code, such as the tests, passes the URL through the
    # Alembic config. The `alembic` command takes it from the application settings.
    url_from_config = context.config.get_main_option("sqlalchemy.url")
    if url_from_config:
        return SecretStr(url_from_config)
    return Settings().database_url


def _migrate(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()


run_migrations()
