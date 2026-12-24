"""Database queries for the LLM calls of a task that are not steps."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.llm_call import LLMCall


def add_call(session: AsyncSession, call: LLMCall) -> None:
    session.add(call)


async def list_calls_of_task(session: AsyncSession, task_id: UUID) -> Sequence[LLMCall]:
    calls = await session.scalars(select(LLMCall).where(LLMCall.task_id == task_id))
    return calls.all()
