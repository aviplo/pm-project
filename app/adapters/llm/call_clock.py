"""Measures how long an LLM call took."""

import time

from app.adapters.llm.provider import LLMCallUsage

MILLISECONDS_PER_SECOND = 1000


def milliseconds_since(started_at: float) -> int:
    """Whole milliseconds since `started_at`, a reading of `time.perf_counter()`."""
    return round((time.perf_counter() - started_at) * MILLISECONDS_PER_SECOND)


def usage_of_a_call_with_no_response(started_at: float) -> LLMCallUsage:
    """A call that brought no response back took its time and used no tokens."""
    return LLMCallUsage(input_tokens=0, output_tokens=0, duration_ms=milliseconds_since(started_at))
