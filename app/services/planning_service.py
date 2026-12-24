"""The planning use case: turn a submitted task into a stored, valid plan."""

import logging
from datetime import UTC, datetime
from uuid import UUID, uuid7

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.registry import list_actions_by_agent
from app.domain.llm_call import LLMCallRole
from app.domain.plan import Plan, PlanStep
from app.domain.plan_validation import find_plan_problems
from app.domain.scheduling import compute_parallel_groups
from app.domain.step import StepStatus
from app.domain.task import TaskConstraints
from app.errors import PlanRejectedError, TaskFailedError
from app.infra.traced import traced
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
from app.services.recorded_llm_calls import RecordedLLMCalls

# The first plan, and two repairs of it.
PLANNING_ATTEMPTS = 3

logger = logging.getLogger(__name__)


class PlanningService:
    """Plans tasks in the background, so it opens its own database sessions."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        llm_calls: RecordedLLMCalls,
        max_plan_steps: int,
    ) -> None:
        self._session_factory = session_factory
        self._llm_calls = llm_calls
        self._max_plan_steps = max_plan_steps

    @traced("Planning")
    async def plan_task(self, task_id: UUID) -> None:
        """Gives the task a stored, valid plan. Raises `TaskFailedError` when it cannot."""
        # Committed on its own, before the planner is called, so a client that reads the
        # task during the call sees that planning has started.
        async with self._session_factory.begin() as session:
            task = await task_service.mark_as_planning(session, task_id)
        try:
            steps = await self._make_a_valid_plan(task)
            await self._store_plan(task_id, steps)
        except PlanRejectedError as rejection:
            raise TaskFailedError(str(rejection)) from rejection

    async def _make_a_valid_plan(self, task: Task) -> list[PlanStep]:
        """Asks the planner, and asks again while the plan is invalid, up to the attempt limit."""
        actions_by_agent = list_actions_by_agent()
        constraints = TaskConstraints.model_validate(task.constraints)
        planner_request = build_planner_request(task.goal, constraints, actions_by_agent)
        request = planner_request
        problems: list[str] = []
        for attempt in range(1, PLANNING_ATTEMPTS + 1):
            plan = await self._llm_calls.ask_or_fail_the_task(
                task.id,
                role=LLMCallRole.PLANNER,
                system_prompt=PLANNER_SYSTEM_PROMPT,
                user_prompt=request,
                answer_type=Plan,
            )
            problems = find_plan_problems(plan.steps, actions_by_agent, self._max_plan_steps)
            if not problems:
                return plan.steps
            logger.warning(
                "The plan of attempt %d of %d is invalid: %s",
                attempt,
                PLANNING_ATTEMPTS,
                " ".join(problems),
            )
            request = build_plan_repair_request(planner_request, plan, problems)
        raise PlanRejectedError(PLANNING_ATTEMPTS, problems)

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
        logger.info(
            "Plan stored (steps %d, parallel groups %d)", len(steps), len(plan.parallel_groups)
        )
