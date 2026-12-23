"""Request and response bodies for task submission and status."""

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool

from app.domain.task import OutputFormat, TaskStatus

GOAL_MAX_LENGTH = 2000


class TaskConstraints(BaseModel):
    # The assignment defines constraints as open JSON, so unknown keys are kept.
    model_config = ConfigDict(extra="allow")

    max_words: Annotated[int, Field(gt=0, strict=True)] | None = None
    tone: str | None = None
    include_code_examples: StrictBool | None = None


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
