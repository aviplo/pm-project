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


class TaskResultDetails(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    task_id: UUID
    status: TaskStatus
    # Null unless the task completed.
    result: ResultDetails | None
    # Null unless the task failed.
    error: str | None
    # One entry per step that has finished, in the order the steps finished.
    execution_trace: list[TraceEntry]
    total_tokens: int
    total_input_tokens: int
    total_output_tokens: int
    # Null until the task has finished.
    total_time_ms: int | None
