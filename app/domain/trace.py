"""The execution trace of a task: what each step that finished produced, and why a step has
no output when it failed or was skipped."""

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
    @property
    def attempts(self) -> int: ...


class CompletedTraceEntry(BaseModel):
    """One agent output: the keys of the assignment's agent output format, and `attempts`."""

    step_id: str
    agent: str
    status: Literal[StepStatus.COMPLETED]
    output: AgentAnswer
    # The sums over all the LLM calls of the step, the failed ones included.
    tokens_used: int
    execution_time_ms: int
    # How many LLM calls the step made: more than one when a failed call was sent again.
    attempts: int


class FailedTraceEntry(BaseModel):
    """The same keys with no output, and one more key that only a failed entry has."""

    step_id: str
    agent: str
    status: Literal[StepStatus.FAILED]
    output: None
    # What was recorded for the failed calls: tokens are 0 only when no response arrived,
    # and the time is 0 only when no call was made.
    tokens_used: int
    execution_time_ms: int
    attempts: int
    # The reason of the last attempt.
    error: str


class SkippedTraceEntry(BaseModel):
    """A step that never ran, because a step it is built on failed."""

    step_id: str
    agent: str
    status: Literal[StepStatus.SKIPPED]
    output: None
    # All 0, as stored: a skipped step makes no LLM call.
    tokens_used: int
    execution_time_ms: int
    attempts: int
    # Which failed step ruled it out.
    error: str


type TraceEntry = CompletedTraceEntry | FailedTraceEntry | SkippedTraceEntry


def execution_trace_of(steps: Sequence[RecordedStep]) -> list[TraceEntry]:
    """One entry per step that has finished or was skipped, in the order that happened."""
    finished_steps = [step for step in steps if step.completed_at is not None]
    finished_steps.sort(key=_time_it_finished)
    return [_entry_of(step) for step in finished_steps]


def _time_it_finished(step: RecordedStep) -> datetime:
    assert step.completed_at is not None
    return step.completed_at


def _entry_of(step: RecordedStep) -> TraceEntry:
    if step.status is StepStatus.FAILED:
        return _failed_entry_of(step)
    if step.status is StepStatus.SKIPPED:
        return _skipped_entry_of(step)
    return _completed_entry_of(step)


def _failed_entry_of(step: RecordedStep) -> FailedTraceEntry:
    return FailedTraceEntry(
        step_id=step.id,
        agent=step.agent,
        status=StepStatus.FAILED,
        output=None,
        tokens_used=_tokens_used_by(step),
        execution_time_ms=step.execution_time_ms or 0,
        attempts=step.attempts,
        error=step.error or "",
    )


def _skipped_entry_of(step: RecordedStep) -> SkippedTraceEntry:
    return SkippedTraceEntry(
        step_id=step.id,
        agent=step.agent,
        status=StepStatus.SKIPPED,
        output=None,
        tokens_used=_tokens_used_by(step),
        execution_time_ms=step.execution_time_ms or 0,
        attempts=step.attempts,
        error=step.error or "",
    )


def _completed_entry_of(step: RecordedStep) -> CompletedTraceEntry:
    return CompletedTraceEntry(
        step_id=step.id,
        agent=step.agent,
        status=StepStatus.COMPLETED,
        output=AgentAnswer.model_validate(step.output),
        tokens_used=_tokens_used_by(step),
        execution_time_ms=step.execution_time_ms or 0,
        attempts=step.attempts,
    )


def _tokens_used_by(step: RecordedStep) -> int:
    # A step that made no call has no token counts.
    return (step.input_tokens or 0) + (step.output_tokens or 0)
