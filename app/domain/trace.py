"""The execution trace of a task: what each finished step produced."""

from collections.abc import Sequence
from datetime import datetime
from typing import Any, Literal, Protocol

from pydantic import BaseModel

from app.domain.agent_output import AgentAnswer
from app.domain.step import StepStatus


class RecordedStep(Protocol):
    """What the trace reads from a stored step, so this module needs no database model."""

    @property
    def id(self) -> str: ...
    @property
    def agent(self) -> str: ...
    @property
    def status(self) -> StepStatus: ...
    @property
    def completed_at(self) -> datetime | None: ...
    @property
    def output(self) -> dict[str, Any] | None: ...
    @property
    def input_tokens(self) -> int | None: ...
    @property
    def output_tokens(self) -> int | None: ...
    @property
    def execution_time_ms(self) -> int | None: ...
    @property
    def error(self) -> str | None: ...


class CompletedTraceEntry(BaseModel):
    """One agent output, with exactly the keys of the assignment's agent output format."""

    step_id: str
    agent: str
    status: Literal[StepStatus.COMPLETED]
    output: AgentAnswer
    tokens_used: int
    execution_time_ms: int


class FailedTraceEntry(BaseModel):
    """The same keys with no output, and one more key that only a failed entry has."""

    step_id: str
    agent: str
    status: Literal[StepStatus.FAILED]
    output: None
    # What was recorded for the failed call: tokens are 0 only when no response arrived,
    # and the time is 0 only when no call was made.
    tokens_used: int
    execution_time_ms: int
    error: str


type TraceEntry = CompletedTraceEntry | FailedTraceEntry


def execution_trace_of(steps: Sequence[RecordedStep]) -> list[TraceEntry]:
    """One entry per step that has finished, in the order the steps finished."""
    finished_steps = [step for step in steps if step.completed_at is not None]
    finished_steps.sort(key=_time_it_finished)
    return [_entry_of(step) for step in finished_steps]


def _time_it_finished(step: RecordedStep) -> datetime:
    assert step.completed_at is not None
    return step.completed_at


def _entry_of(step: RecordedStep) -> TraceEntry:
    tokens_used = (step.input_tokens or 0) + (step.output_tokens or 0)
    execution_time_ms = step.execution_time_ms or 0
    if step.status is StepStatus.FAILED:
        return FailedTraceEntry(
            step_id=step.id,
            agent=step.agent,
            status=StepStatus.FAILED,
            output=None,
            tokens_used=tokens_used,
            execution_time_ms=execution_time_ms,
            error=step.error or "",
        )
    return CompletedTraceEntry(
        step_id=step.id,
        agent=step.agent,
        status=StepStatus.COMPLETED,
        output=AgentAnswer.model_validate(step.output),
        tokens_used=tokens_used,
        execution_time_ms=execution_time_ms,
    )
