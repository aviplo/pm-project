"""The reason a client reads when an LLM call failed, on the task or on the step."""

from app.adapters.llm.errors import LLMProviderError


def reason_for_a_failed_call(caller: str, provider_error: LLMProviderError) -> str:
    """Names who made the LLM call, the kind of error, and what the provider said."""
    return f"The {caller} call failed ({type(provider_error).__name__}): {provider_error}"
