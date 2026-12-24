"""The execution trace of a task: what each step that finished produced, and why a step has
no output when it failed, was skipped or was cancelled."""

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


class TraceEntryWithoutOutput(BaseModel):
    """The same keys with no output, and one more key: why the step has none."""

    step_id: str
    agent: str
    output: None
    # What was recorded for the calls that returned: tokens are 0 when no response arrived,
    # and the time is 0 when no call was made.
    tokens_used: int
    execution_time_ms: int
    attempts: int
    error: str


class FailedTraceEntry(TraceEntryWithoutOutput):
    """`error` is the reason of the last attempt."""

    status: Literal[StepStatus.FAILED]


class SkippedTraceEntry(TraceEntryWithoutOutput):
    """A step that never ran, so its numbers are all 0. `error` names the failed step that
    ruled it out."""

    status: Literal[StepStatus.SKIPPED]


class CancelledTraceEntry(TraceEntryWithoutOutput):
    """A step that was stopped before it finished. `error` says what stopped it. A call
    that was cut reported nothing, so it is not in the numbers."""

    status: Literal[StepStatus.CANCELLED]


type TraceEntry = CompletedTraceEntry | FailedTraceEntry | SkippedTraceEntry | CancelledTraceEntry


def execution_trace_of(steps: Sequence[RecordedStep]) -> list[TraceEntry]:
    """One entry per step that has ended, in the order the steps ended: completed, failed,
    skipped or cancelled."""
    finished_steps = [step for step in steps if step.completed_at is not None]
    finished_steps.sort(key=_time_it_finished)
    return [_entry_of(step) for step in finished_steps]


def _time_it_finished(step: RecordedStep) -> datetime:
    assert step.completed_at is not None
    return step.completed_at


def _entry_of(step: RecordedStep) -> TraceEntry:
    if step.status is StepStatus.FAILED:
        return FailedTraceEntry(status=StepStatus.FAILED, **_keys_without_output_of(step))
    if step.status is StepStatus.SKIPPED:
        return SkippedTraceEntry(status=StepStatus.SKIPPED, **_keys_without_output_of(step))
    if step.status is StepStatus.CANCELLED:
        return CancelledTraceEntry(status=StepStatus.CANCELLED, **_keys_without_output_of(step))
    return _completed_entry_of(step)


def _keys_without_output_of(step: RecordedStep) -> dict[str, Any]:
    return {
        "step_id": step.id,
        "agent": step.agent,
        "output": None,
        "tokens_used": _tokens_used_by(step),
        "execution_time_ms": step.execution_time_ms or 0,
        "attempts": step.attempts,
        "error": step.error or "",
    }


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
