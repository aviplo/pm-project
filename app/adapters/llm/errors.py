"""Typed errors of an LLM call. A provider raises these and never its vendor's own errors."""

from app.adapters.llm.provider import NO_LLM_CALL, LLMCallUsage


class LLMProviderError(Exception):
    """An LLM call did not produce a usable answer."""

    # What the failed call used. Whoever made the call sets it on the error; an error raised
    # before any call was made keeps this value.
    usage: LLMCallUsage = NO_LLM_CALL


class LLMRateLimitedError(LLMProviderError):
    """The provider refused the call because too many were sent in a short time."""


class LLMInvalidAnswerError(LLMProviderError):
    """The model answered, but the answer breaks the rules of the type that was asked for."""

    def __init__(self) -> None:
        super().__init__("The answer of the model does not fit what was asked for")


class LLMTimedOutError(LLMProviderError):
    """The call took too long, by the service's own deadline or by the provider's."""


class LLMProviderUnavailableError(LLMProviderError):
    """The provider could not be reached, or it failed on its own side."""


class LLMCallRejectedError(LLMProviderError):
    """The provider will not accept this call, however often it is sent.

    The request is wrong, the key is not allowed to make it, or the account has reached
    its spending limit.
    """


class LLMRefusedError(LLMProviderError):
    """The model declined to answer the request."""

    def __init__(self) -> None:
        super().__init__("The model declined to answer the request")


class LLMOutputCutOffError(LLMProviderError):
    """The answer ran out of room before it was complete."""

    def __init__(self) -> None:
        super().__init__("The answer was cut off before it was complete")


class LLMOverloadedError(LLMProviderError):
    """The provider is up but has no capacity for the call right now."""
