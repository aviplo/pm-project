"""LLM calls of a task that are not steps: each one is made and recorded here."""

from datetime import UTC, datetime
from uuid import UUID, uuid7

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.llm.errors import LLMProviderError
from app.adapters.llm.provider import NO_LLM_CALL, LLMCallUsage, LLMProvider
from app.domain.llm_call import LLMCallRole
from app.errors import TaskFailedError
from app.models.llm_call import LLMCall
from app.repositories import llm_call_repository
from app.services.failure_reasons import reason_for_a_failed_call


class RecordedLLMCalls:
    """Makes the planner's and the synthesizer's calls, and records what each one used.

    Every call is recorded, also one that failed and one whose answer the caller then
    rejects, so the token totals of a task cover what was really spent on it. This is
    also the one place that turns a provider error of such a call into a failed task.
    """

    def __init__(
        self, session_factory: async_sessionmaker[AsyncSession], provider: LLMProvider
    ) -> None:
        self._session_factory = session_factory
        self._provider = provider

    async def ask[AnswerType: BaseModel](
        self,
        task_id: UUID,
        role: LLMCallRole,
        system_prompt: str,
        user_prompt: str,
        answer_type: type[AnswerType],
    ) -> AnswerType:
        """Makes one LLM call for the task and returns its checked answer.

        Raises `TaskFailedError`, with a reason that names the role, when the provider fails.
        """
        try:
            llm_answer = await self._provider.generate_answer(
                system_prompt=system_prompt, user_prompt=user_prompt, answer_type=answer_type
            )
        except LLMProviderError as provider_error:
            await self._record(task_id, role, provider_error.usage)
            # No second attempt here: retrying provider errors is the failure policy's job.
            raise TaskFailedError(
                reason_for_a_failed_call(role, provider_error)
            ) from provider_error
        await self._record(task_id, role, llm_answer.usage)
        return llm_answer.answer

    async def _record(self, task_id: UUID, role: LLMCallRole, usage: LLMCallUsage) -> None:
        # An error raised before any call was made, such as a missing API key, is not a call.
        if usage == NO_LLM_CALL:
            return
        call = LLMCall(
            id=uuid7(),
            task_id=task_id,
            role=role,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            duration_ms=usage.duration_ms,
            called_at=datetime.now(UTC),
        )
        # Its own commit, so the call stays recorded whatever happens to the task after it.
        async with self._session_factory.begin() as session:
            llm_call_repository.add_call(session, call)
