"""The vocabulary of an LLM call that is not a step of a plan."""

from enum import StrEnum


class LLMCallRole(StrEnum):
    """Who made the call."""

    PLANNER = "planner"
    SYNTHESIZER = "synthesizer"
    SUMMARIZER = "summarizer"
