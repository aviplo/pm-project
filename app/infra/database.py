"""The async database engine and the factory that every session comes from."""

from pydantic import SecretStr
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


def create_database_engine(database_url: SecretStr) -> AsyncEngine:
    return create_async_engine(database_url.get_secret_value())


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    # Objects stay readable after the commit, so a response can be built from them.
    return async_sessionmaker(engine, expire_on_commit=False)
