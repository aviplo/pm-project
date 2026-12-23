"""Typed errors of an LLM call. A provider raises these and never its vendor's own errors."""


class LLMProviderError(Exception):
    """An LLM call did not produce a usable answer."""


class LLMRateLimitedError(LLMProviderError):
    """The provider refused the call because too many were sent in a short time."""


class LLMInvalidAnswerError(LLMProviderError):
    """The model answered, but the answer breaks the rules of the type that was asked for."""


class LLMTimedOutError(LLMProviderError):
    """The call took longer than the service allows and was cut off."""

    def __init__(self, timeout_seconds: float) -> None:
        super().__init__(f"The LLM call was cut off after {timeout_seconds:g} seconds")
