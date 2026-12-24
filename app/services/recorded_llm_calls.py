"""LLM calls of a task that are not steps: each one is made and recorded here."""

from datetime import UTC, datetime
from uuid import UUID, uuid7

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.llm.errors import LLMProviderError
from app.adapters.llm.provider import NO_LLM_CALL, LLMAnswer, LLMCallUsage, LLMProvider
from app.domain.llm_call import LLMCallRole
from app.errors import TaskFailedError
from app.models.llm_call import LLMCall
from app.repositories import llm_call_repository
from app.services.failure_reasons import reason_for_a_failed_call
from app.services.retried_calls import RetriedCalls


class RecordedLLMCalls:
    """Makes the calls that are not a step of a plan, and records what each one used.

    Every call is recorded, also each failed attempt and one whose answer the caller then
    rejects, so the token totals of a task cover what was really spent on it. This is
    also the one place that turns a provider error of such a call into a failed task.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        provider: LLMProvider,
        retried_calls: RetriedCalls,
    ) -> None:
        self._session_factory = session_factory
        self._provider = provider
        self._retried_calls = retried_calls

    async def ask_or_fail_the_task[AnswerType: BaseModel](
        self,
        task_id: UUID,
        role: LLMCallRole,
        system_prompt: str,
        user_prompt: str,
        answer_type: type[AnswerType],
    ) -> AnswerType:
        """Asks once for the task and returns the checked answer.

        Raises `TaskFailedError`, with a reason that names the role and the last error, when
        the policy gives up.
        """
        try:
            return await self.ask(task_id, role, system_prompt, user_prompt, answer_type)
        except LLMProviderError as last_error:
            raise TaskFailedError(reason_for_a_failed_call(role, last_error)) from last_error

    async def ask[AnswerType: BaseModel](
        self,
        task_id: UUID,
        role: LLMCallRole,
        system_prompt: str,
        user_prompt: str,
        answer_type: type[AnswerType],
    ) -> AnswerType:
        """Asks once for the task and returns the checked answer. A call that fails is sent
        again when the failure policy says so, and every attempt is recorded.

        Raises the provider error of the last attempt when the policy gives up, for a
        caller whose failed call does not fail the whole task.
        """

        async def call_the_provider() -> LLMAnswer[AnswerType]:
            return await self._provider.generate_answer(
                system_prompt=system_prompt, user_prompt=user_prompt, answer_type=answer_type
            )

        async def record_the_failed_attempt(provider_error: LLMProviderError) -> None:
            await self._record(task_id, role, provider_error.usage)

        llm_answer = await self._retried_calls.make(call_the_provider, record_the_failed_attempt)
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
