"""The vocabulary of an execution step."""

from enum import StrEnum


class StepStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"
    # Stopped before it finished, through no failure of its own.
    CANCELLED = "cancelled"


# A step with one of these has no output and never will: a result written without it is partial.
STATUSES_OF_A_MISSING_STEP = frozenset(
    {StepStatus.FAILED, StepStatus.SKIPPED, StepStatus.CANCELLED}
)
