"""What a route can ask FastAPI to hand it."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """One session per request: committed when the route succeeds, rolled back when it raises."""
    # `app.state` is untyped, so the type is stated here; `create_app` is what sets it.
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    async with session_factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
        await session.commit()


# The "function" scope commits before the response is sent, so a client that reads a task
# right after submitting it always finds it.
SessionDependency = Annotated[AsyncSession, Depends(get_session, scope="function")]
