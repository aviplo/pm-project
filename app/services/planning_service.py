"""The planning use case: turn a submitted task into a stored, valid plan."""

import logging
from datetime import UTC, datetime
from uuid import UUID, uuid7

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.llm.errors import LLMProviderError
from app.adapters.llm.provider import LLMProvider
from app.agents.registry import list_actions_by_agent
from app.domain.plan import Plan, PlanStep
from app.domain.plan_validation import find_plan_problems
from app.domain.scheduling import compute_parallel_groups
from app.domain.step import StepStatus
from app.domain.task import TaskConstraints
from app.errors import PlanRejectedError
from app.models.execution_plan import ExecutionPlan
from app.models.execution_step import ExecutionStep
from app.models.task import Task
from app.prompts.planner import (
    PLANNER_SYSTEM_PROMPT,
    build_plan_repair_request,
    build_planner_request,
)
from app.repositories import execution_repository
from app.services import task_service

# The first plan, and two repairs of it.
PLANNING_ATTEMPTS = 3
UNEXPECTED_ERROR_REASON = "Planning stopped on an unexpected error in the service."

logger = logging.getLogger(__name__)


class PlanningService:
    """Plans tasks in the background, so it opens its own database sessions."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        provider: LLMProvider,
        max_plan_steps: int,
    ) -> None:
        self._session_factory = session_factory
        self._provider = provider
        self._max_plan_steps = max_plan_steps

    async def plan_task(self, task_id: UUID) -> None:
        """Gives the task a stored, valid plan, or ends it as failed with the reason."""
        # Committed on its own, before the planner is called, so a client that reads the
        # task during the call sees that planning has started.
        async with self._session_factory.begin() as session:
            task = await task_service.mark_as_planning(session, task_id)
        try:
            steps = await self._make_a_valid_plan(task)
            await self._store_plan(task_id, steps)
        except PlanRejectedError as rejection:
            await self._mark_as_failed(task_id, reason=str(rejection))
        except LLMProviderError as provider_error:
            # No second attempt here: retrying provider errors is the failure policy's job.
            await self._mark_as_failed(task_id, reason=_reason_for(provider_error))
        except Exception:
            # The details go to the log only: they can hold what a client must not see.
            logger.exception("Planning task %s stopped on an unexpected error", task_id)
            await self._mark_as_failed(task_id, reason=UNEXPECTED_ERROR_REASON)

    async def _mark_as_failed(self, task_id: UUID, reason: str) -> None:
        async with self._session_factory.begin() as session:
            await task_service.mark_as_failed(session, task_id, reason)

    async def _make_a_valid_plan(self, task: Task) -> list[PlanStep]:
        """Asks the planner, and asks again while the plan is invalid, up to the attempt limit."""
        actions_by_agent = list_actions_by_agent()
        constraints = TaskConstraints.model_validate(task.constraints)
        planner_request = build_planner_request(task.goal, constraints, actions_by_agent)
        request = planner_request
        problems: list[str] = []
        for _attempt in range(PLANNING_ATTEMPTS):
            plan = await self._ask_the_planner(request)
            problems = find_plan_problems(plan.steps, actions_by_agent, self._max_plan_steps)
            if not problems:
                return plan.steps
            request = build_plan_repair_request(planner_request, plan, problems)
        raise PlanRejectedError(PLANNING_ATTEMPTS, problems)

    async def _ask_the_planner(self, request: str) -> Plan:
        planner_answer = await self._provider.generate_answer(
            system_prompt=PLANNER_SYSTEM_PROMPT, user_prompt=request, answer_type=Plan
        )
        return planner_answer.answer

    async def _store_plan(self, task_id: UUID, steps: list[PlanStep]) -> None:
        plan = ExecutionPlan(
            id=uuid7(),
            task_id=task_id,
            parallel_groups=compute_parallel_groups(steps),
            created_at=datetime.now(UTC),
            steps=[
                ExecutionStep(
                    id=step.id,
                    position=position,
                    agent=step.agent,
                    action=step.action,
                    input=step.input,
                    dependencies=step.dependencies,
                    status=StepStatus.PENDING,
                )
                for position, step in enumerate(steps)
            ],
        )
        async with self._session_factory.begin() as session:
            execution_repository.add_plan(session, plan)


def _reason_for(provider_error: LLMProviderError) -> str:
    return f"The planner call failed ({type(provider_error).__name__}): {provider_error}"
