"""Response bodies for the result of a task."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.domain.synthesis import Conflict, ProvenanceEntry
from app.domain.task import OutputFormat, TaskStatus
from app.domain.trace import TraceEntry


class ResultDetails(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    content: str
    format: OutputFormat
    word_count: int
    provenance: list[ProvenanceEntry]
    conflicts: list[Conflict]
    # True when a step failed and the result was written from the final steps that completed.
    partial: bool
    # The ids of the steps that failed or were skipped, in the plan's order. Empty for a
    # full result. The reason of each is in the execution trace.
    missing_steps: list[str]


class TaskResultDetails(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    task_id: UUID
    status: TaskStatus
    # Null unless the task completed.
    result: ResultDetails | None
    # Null unless the task failed.
    error: str | None
    # One entry per step that has finished or was skipped, in the order that happened.
    execution_trace: list[TraceEntry]
    total_tokens: int
    total_input_tokens: int
    total_output_tokens: int
    # Null until the task has finished.
    total_time_ms: int | None
