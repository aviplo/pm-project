"""The vocabulary of a task: its statuses, its output formats and its constraints."""

from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictBool


class TaskStatus(StrEnum):
    PENDING = "pending"
    PLANNING = "planning"
    EXECUTING = "executing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


# The statuses a task never leaves.
FINAL_TASK_STATUSES = frozenset({TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED})


class OutputFormat(StrEnum):
    MARKDOWN = "markdown"
    TEXT = "text"


class TaskConstraints(BaseModel):
    # The assignment defines constraints as open JSON, so unknown keys are kept.
    model_config = ConfigDict(extra="allow")

    max_words: Annotated[int, Field(gt=0, strict=True)] | None = None
    tone: str | None = None
    include_code_examples: StrictBool | None = None
