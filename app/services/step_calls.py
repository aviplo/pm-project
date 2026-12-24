"""The LLM calls one step makes: how many there were and what they add up to."""

import time

from app.adapters.llm.call_clock import milliseconds_since
from app.adapters.llm.provider import LLMCallUsage


class StepCalls:
    """A step shows the sum over all its attempts, so the totals of a task add up."""

    def __init__(self) -> None:
        self.attempts = 0
        self._input_tokens = 0
        self._output_tokens = 0
        self._duration_ms = 0
        self._last_start: float | None = None

    def start_a_call(self) -> None:
        self.attempts += 1
        self._last_start = time.perf_counter()

    def add(self, usage: LLMCallUsage) -> None:
        self._input_tokens += usage.input_tokens
        self._output_tokens += usage.output_tokens
        self._duration_ms += usage.duration_ms

    def add_the_time_of_the_call_that_stopped(self) -> None:
        # An unexpected error carries no numbers of a call, so the time since the call
        # started is measured here. Unlike the time of a call, this includes any wait for
        # a free call slot.
        if self._last_start is None:
            return
        self._duration_ms += milliseconds_since(self._last_start)

    @property
    def usage(self) -> LLMCallUsage:
        return LLMCallUsage(self._input_tokens, self._output_tokens, self._duration_ms)
