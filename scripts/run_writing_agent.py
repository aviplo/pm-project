"""Runs the writing agent once against the real Claude API and prints the result.

This is the manual check of the Claude provider, which has no automated test. It makes one
paid call. Run it from the repository root:

    uv run --env-file .env python -m scripts.run_writing_agent "Write a haiku about queues."
"""

import asyncio
import sys

from pydantic import SecretStr

from app.adapters.llm.claude_provider import ClaudeProvider
from app.adapters.llm.errors import LLMProviderError
from app.adapters.llm.limited_provider import LimitedLLMProvider
from app.agents.registry import AgentRegistry
from app.domain.agent_output import AgentOutput
from app.domain.task import TaskConstraints
from app.settings import Settings

DEFAULT_INSTRUCTION = "Write two sentences that explain what a task queue is, for a beginner."
MANUAL_RUN_STEP_ID = "manual_run"
# The script never opens a database connection, but the settings require a URL.
UNUSED_DATABASE_URL = SecretStr("postgresql+asyncpg://unused")
MISSING_KEY_MESSAGE = (
    "ANTHROPIC_API_KEY is missing. Put it in .env and run with `uv run --env-file .env`."
)


def main() -> None:
    settings = Settings(database_url=UNUSED_DATABASE_URL)
    if not settings.anthropic_api_key.get_secret_value():
        sys.exit(MISSING_KEY_MESSAGE)
    instruction = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_INSTRUCTION
    try:
        output = asyncio.run(run_writing_agent(settings, instruction))
    except LLMProviderError as provider_error:
        sys.exit(f"{type(provider_error).__name__}: {provider_error}")
    print_output(settings.llm_model, output)


async def run_writing_agent(settings: Settings, instruction: str) -> AgentOutput:
    claude_provider = ClaudeProvider(
        api_key=settings.anthropic_api_key,
        model=settings.llm_model,
        max_output_tokens=settings.llm_max_output_tokens,
    )
    limited_provider = LimitedLLMProvider(
        claude_provider,
        max_concurrent_calls=settings.llm_max_concurrent_calls,
        call_timeout_seconds=settings.llm_call_timeout_seconds,
    )
    writing_agent = AgentRegistry(limited_provider).find_agent("writing")
    return await writing_agent.run(
        step_id=MANUAL_RUN_STEP_ID,
        action="compose",
        instruction=instruction,
        constraints=TaskConstraints(),
    )


def print_output(model: str, output: AgentOutput) -> None:
    print(output.model_dump_json(indent=2))
    print(f"model: {model}")
    print(f"input tokens: {output.input_tokens}, output tokens: {output.output_tokens}")


if __name__ == "__main__":
    main()
