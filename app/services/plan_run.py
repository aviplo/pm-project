"""One run of one plan: when each step starts, and what the steps ended with."""

import asyncio
from collections.abc import Callable, Collection, Coroutine, Sequence
from dataclasses import dataclass
from typing import Any

from app.domain.plan import PlanStep
from app.domain.scheduling import steps_that_can_start
from app.domain.step_context import StepOutput, outputs_a_step_receives


@dataclass(frozen=True)
class StepFailure:
    step_id: str
    reason: str


@dataclass(frozen=True)
class PlanRunOutcome:
    # In the order the steps failed. Empty when every step completed.
    failures: Sequence[StepFailure]
    completed_step_ids: Collection[str]


type StepResult = StepOutput | StepFailure
type StepRunner = Callable[[PlanStep, Sequence[StepOutput]], Coroutine[Any, Any, StepResult]]


class PlanRun:
    """Starts each step the moment the steps it depends on have completed.

    A failed step does not stop the run: the steps that are not built on it still start.

    Steps that do not depend on each other run at the same time, and a chain of steps runs
    one after another. How a step is run is the caller's business: it passes `run_step`.
    """

    def __init__(self, steps: Sequence[PlanStep], run_step: StepRunner) -> None:
        self._waiting_steps = list(steps)
        self._run_step = run_step
        self._running_steps: set[asyncio.Task[StepResult]] = set()
        self._outputs_by_step_id: dict[str, StepOutput] = {}
        self._failures: list[StepFailure] = []

    async def run_to_the_end(self) -> PlanRunOutcome:
        """Returns once no step is running and no step can start any more."""
        try:
            self._start_the_steps_that_can_start()
            while self._running_steps:
                await self._collect_the_steps_that_finished()
                self._start_the_steps_that_can_start()
        finally:
            await self._cancel_the_running_steps()
        return PlanRunOutcome(self._failures, self._outputs_by_step_id.keys())

    def _start_the_steps_that_can_start(self) -> None:
        # A step built on a failed step never gets here: the output it waits for never comes.
        for step in steps_that_can_start(self._waiting_steps, self._outputs_by_step_id.keys()):
            self._waiting_steps.remove(step)
            dependency_outputs = outputs_a_step_receives(
                step.dependencies, self._outputs_by_step_id
            )
            self._running_steps.add(asyncio.create_task(self._run_step(step, dependency_outputs)))

    async def _collect_the_steps_that_finished(self) -> None:
        finished_steps, self._running_steps = await asyncio.wait(
            self._running_steps, return_when=asyncio.FIRST_COMPLETED
        )
        for finished_step in finished_steps:
            # Raises here when the step hit an error it does not handle itself.
            self._record(finished_step.result())

    def _record(self, result: StepResult) -> None:
        if isinstance(result, StepFailure):
            self._failures.append(result)
            return
        self._outputs_by_step_id[result.step_id] = result

    async def _cancel_the_running_steps(self) -> None:
        # Steps are still running here only when the run was cancelled or raised.
        for running_step in self._running_steps:
            running_step.cancel()
        await asyncio.gather(*self._running_steps, return_exceptions=True)
