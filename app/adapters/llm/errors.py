"""Typed errors of an LLM call. A provider raises these and never its vendor's own errors."""


class LLMProviderError(Exception):
    """An LLM call did not produce a usable answer."""


class LLMRateLimitedError(LLMProviderError):
    """The provider refused the call because too many were sent in a short time."""


class LLMInvalidAnswerError(LLMProviderError):
    """The model answered, but the answer breaks the rules of the type that was asked for."""
