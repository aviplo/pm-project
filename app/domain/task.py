"""The vocabulary of a task: the statuses it moves through and the output formats it can ask for."""

from enum import StrEnum


class TaskStatus(StrEnum):
    PENDING = "pending"
    PLANNING = "planning"
    EXECUTING = "executing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class OutputFormat(StrEnum):
    MARKDOWN = "markdown"
    TEXT = "text"
