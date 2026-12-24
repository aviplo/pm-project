"""The progress of a task: how many of its steps are done and which one is running."""

from collections.abc import Sequence
from typing import Protocol

from pydantic import BaseModel

from app.domain.step import StepStatus


class StepWithStatus(Protocol):
    @property
    def id(self) -> str: ...
    @property
    def status(self) -> StepStatus: ...


class Progress(BaseModel):
    """The assignment's progress format."""

    total_steps: int
    completed_steps: int
    # The assignment has one current step, but several can run at once. This is the first
    # running step in the plan's order; None when no step is running.
    current_step: str | None


def progress_of(steps_in_plan_order: Sequence[StepWithStatus]) -> Progress:
    running_step_ids = [
        step.id for step in steps_in_plan_order if step.status is StepStatus.RUNNING
    ]
    completed_steps = [step for step in steps_in_plan_order if step.status is StepStatus.COMPLETED]
    return Progress(
        total_steps=len(steps_in_plan_order),
        completed_steps=len(completed_steps),
        current_step=running_step_ids[0] if running_step_ids else None,
    )
