"""The result use case: what a task has produced and what it has cost so far."""

from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.step import STATUSES_OF_A_MISSING_STEP
from app.domain.synthesis import Conflict, ProvenanceEntry
from app.domain.task import OutputFormat, TaskStatus
from app.domain.trace import TraceEntry
from app.models.task import Task
from app.repositories import llm_call_repository, task_result_repository
from app.services import task_service


@dataclass(frozen=True)
class FinalResult:
    content: str
    format: OutputFormat
    word_count: int
    provenance: list[ProvenanceEntry]
    conflicts: list[Conflict]
    # The ids of the steps that ended with no output, in the plan's order. A result is
    # written only for a task whose plan ran to the end, so they failed or were skipped.
    missing_steps: list[str]

    @property
    def partial(self) -> bool:
        """Whether the result was written without the work of some steps."""
        return bool(self.missing_steps)


@dataclass(frozen=True)
class TaskResultReport:
    """One shape for every task, finished or not."""

    task_id: UUID
    status: TaskStatus
    # None unless the task completed.
    result: FinalResult | None
    error: str | None
    # The same trace the task itself shows.
    execution_trace: list[TraceEntry]
    # Of every LLM call of the task made so far: its steps, the planner, the synthesizer and
    # the summaries of long outputs.
    total_input_tokens: int
    total_output_tokens: int
    # From submission until the task finished, as a clock measures it. None until then.
    total_time_ms: int | None

    @property
    def total_tokens(self) -> int:
        return self.total_input_tokens + self.total_output_tokens


async def get_task_result(session: AsyncSession, task_id: UUID) -> TaskResultReport:
    task = await task_service.get_task(session, task_id)
    calls_outside_the_steps = await llm_call_repository.list_calls_of_task(session, task_id)
    steps = task.plan.steps if task.plan is not None else []
    # A step that has not run yet has no token counts.
    step_input_tokens = sum(step.input_tokens or 0 for step in steps)
    step_output_tokens = sum(step.output_tokens or 0 for step in steps)
    other_input_tokens = sum(call.input_tokens for call in calls_outside_the_steps)
    other_output_tokens = sum(call.output_tokens for call in calls_outside_the_steps)
    return TaskResultReport(
        task_id=task.id,
        status=task.status,
        result=await _final_result(session, task),
        error=task.error,
        execution_trace=task.execution_trace,
        total_input_tokens=step_input_tokens + other_input_tokens,
        total_output_tokens=step_output_tokens + other_output_tokens,
        total_time_ms=_total_time_ms(task),
    )


async def _final_result(session: AsyncSession, task: Task) -> FinalResult | None:
    # The status decides, not the row: the task and its result are read by two queries, and
    # the result can be stored between them. So the row is read only for a completed task.
    if task.status is not TaskStatus.COMPLETED:
        return None
    stored_result = await task_result_repository.find_result(session, task.id)
    if stored_result is None:
        return None
    return FinalResult(
        content=stored_result.content,
        format=task.output_format,
        word_count=stored_result.word_count,
        provenance=[ProvenanceEntry.model_validate(entry) for entry in stored_result.provenance],
        conflicts=[Conflict.model_validate(conflict) for conflict in stored_result.conflicts],
        missing_steps=[
            step.id
            for step in task_service.plan_of(task).steps
            if step.status in STATUSES_OF_A_MISSING_STEP
        ],
    )


def _total_time_ms(task: Task) -> int | None:
    if task.finished_at is None:
        return None
    return (task.finished_at - task.created_at) // timedelta(milliseconds=1)
