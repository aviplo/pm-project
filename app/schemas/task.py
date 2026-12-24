"""Request and response bodies for task submission and status."""

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic.config import JsonDict

from app.domain.progress import Progress
from app.domain.task import OutputFormat, TaskConstraints, TaskStatus
from app.domain.trace import CompletedTraceEntry, TraceEntry
from app.schemas.plan import PlanDetails

GOAL_MAX_LENGTH = 2000
SHORTEST_DEADLINE_SECONDS = 1
# One day. A bound is needed at all so that a huge number cannot overflow the date.
LONGEST_DEADLINE_SECONDS = 86_400
DEADLINE_REJECTED_MESSAGE = (
    f"deadline is a whole number of seconds, from {SHORTEST_DEADLINE_SECONDS} to "
    f"{LONGEST_DEADLINE_SECONDS}, counted from the submission"
)

# The task of the assignment, so it can be sent from the docs page as it is.
EXAMPLE_SUBMISSION: JsonDict = {
    "goal": "Write a comparison blog post about Python vs JavaScript for beginners",
    "constraints": {"max_words": 1500, "tone": "friendly", "include_code_examples": True},
    "output_format": "markdown",
}


class TaskSubmission(BaseModel):
    # An unknown field is rejected, so nothing is accepted and then silently ignored.
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        json_schema_extra={"examples": [EXAMPLE_SUBMISSION]},
    )

    goal: Annotated[str, Field(min_length=1, max_length=GOAL_MAX_LENGTH)]
    constraints: TaskConstraints = TaskConstraints()
    output_format: OutputFormat = OutputFormat.MARKDOWN
    deadline: int | None = Field(
        default=None,
        # The bounds are checked by the validator below, with its one message. They are
        # repeated here only so that the generated API docs show them.
        ge=SHORTEST_DEADLINE_SECONDS,
        le=LONGEST_DEADLINE_SECONDS,
        description=(
            "How long the task may take, in seconds, counted from the submission. A whole "
            f"number from {SHORTEST_DEADLINE_SECONDS} to {LONGEST_DEADLINE_SECONDS}. A task "
            "that has not finished by then ends as failed. Leave it out, or send null, "
            "for no limit."
        ),
        examples=[600],
    )

    @field_validator("deadline", mode="before")
    @classmethod
    def deadline_is_a_number_of_seconds(cls, deadline: object) -> int | None:
        # Before pydantic's own conversion, which would read "300", 300.0 and true as
        # numbers. One message for every wrong form, so a client that sent a date learns
        # the unit.
        if deadline is None:
            return None
        if type(deadline) is not int:
            raise ValueError(DEADLINE_REJECTED_MESSAGE)
        if not SHORTEST_DEADLINE_SECONDS <= deadline <= LONGEST_DEADLINE_SECONDS:
            raise ValueError(DEADLINE_REJECTED_MESSAGE)
        return deadline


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
    # Null for a task that was sent without a deadline.
    deadline_at: datetime | None
    # Null unless the task failed.
    error: str | None
    # Null until the planner has produced a valid plan.
    plan: PlanDetails | None
    # Null until the task has a plan.
    progress: Progress | None
    # One entry per step that has ended, in the order the steps ended.
    execution_trace: list[TraceEntry]


class TaskCancelled(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    task_id: UUID
    status: TaskStatus
    # The steps that completed before the task stopped, in the order they finished. Steps
    # that failed, were skipped or were cut are in the execution trace of the task.
    completed_steps: list[CompletedTraceEntry]
