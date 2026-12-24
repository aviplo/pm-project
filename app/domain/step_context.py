"""Context passing: what a step is told about the work done before it."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class StepOutput:
    """The part of a completed step's output that is passed on to the steps that need it."""

    step_id: str
    agent: str
    content: str
    sources: Sequence[str]
    # True when `content` is a summary of the step's output and not the output itself.
    is_a_summary: bool = False


def outputs_a_step_receives(
    dependencies: Sequence[str], completed_outputs: Mapping[str, StepOutput]
) -> list[StepOutput]:
    """The outputs of the steps it depends on, in the order it lists them, and no others."""
    return [completed_outputs[dependency] for dependency in dependencies]
