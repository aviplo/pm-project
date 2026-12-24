"""Request and response bodies for task submission and status."""

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.domain.progress import Progress
from app.domain.task import OutputFormat, TaskConstraints, TaskStatus
from app.domain.trace import CompletedTraceEntry, TraceEntry
from app.schemas.plan import PlanDetails

GOAL_MAX_LENGTH = 2000


class TaskSubmission(BaseModel):
    # An unknown field is rejected, so nothing is accepted and then silently ignored.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    goal: Annotated[str, Field(min_length=1, max_length=GOAL_MAX_LENGTH)]
    constraints: TaskConstraints = TaskConstraints()
    output_format: OutputFormat = OutputFormat.MARKDOWN


class TaskAccepted(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    task_id: UUID = Field(validation_alias="id")
    status: TaskStatus


class TaskDetails(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    task_id: UUID = Field(validation_alias="id")
    status: TaskStatus
    goal: str
    constraints: dict[str, Any]
    output_format: OutputFormat
    created_at: datetime
    updated_at: datetime
    # Null unless the task failed.
    error: str | None
    # Null until the planner has produced a valid plan.
    plan: PlanDetails | None
    # Null until the task has a plan.
    progress: Progress | None
    # One entry per step that has finished or was skipped, in the order that happened.
    execution_trace: list[TraceEntry]


class TaskCancelled(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    task_id: UUID
    status: TaskStatus
    # The steps that completed before the task stopped, in the order they finished. Steps
    # that failed, were skipped or were cut are in the execution trace of the task.
    completed_steps: list[CompletedTraceEntry]
