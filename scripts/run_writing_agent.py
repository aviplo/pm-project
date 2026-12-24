"""Runs the writing agent once against the real Claude API and prints the result.

This is the manual check of the Claude provider, which has no automated test. It makes one
paid call. Run it from the repository root:

    uv run --env-file .env python -m scripts.run_writing_agent "Write a haiku about queues."
"""

import asyncio
import sys

from pydantic import SecretStr

from app.adapters.llm.claude_provider import build_claude_provider
from app.adapters.llm.errors import LLMProviderError
from app.adapters.llm.limited_provider import limit_llm_calls
from app.adapters.llm.provider import LLMAnswer
from app.agents.registry import AgentRegistry
from app.domain.agent_output import AgentAnswer
from app.domain.task import TaskConstraints
from app.settings import Settings

DEFAULT_INSTRUCTION = "Write two sentences that explain what a task queue is, for a beginner."
# The script never opens a database connection, but the settings require a URL.
UNUSED_DATABASE_URL = SecretStr("postgresql+asyncpg://unused")
MISSING_KEY_MESSAGE = (
    "ANTHROPIC_API_KEY is missing. Put it in .env and run with `uv run --env-file .env`."
)


def main() -> None:
    settings = Settings(database_url=UNUSED_DATABASE_URL)
    if not settings.has_llm_api_key:
        sys.exit(MISSING_KEY_MESSAGE)
    instruction = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_INSTRUCTION
    try:
        llm_answer = asyncio.run(run_writing_agent(settings, instruction))
    except LLMProviderError as provider_error:
        sys.exit(f"{type(provider_error).__name__}: {provider_error}")
    print_answer(settings.llm_model, llm_answer)


async def run_writing_agent(settings: Settings, instruction: str) -> LLMAnswer[AgentAnswer]:
    limited_provider = limit_llm_calls(build_claude_provider(settings), settings)
    writing_agent = AgentRegistry(limited_provider).find_agent("writing")
    return await writing_agent.run(
        action="compose",
        instruction=instruction,
        constraints=TaskConstraints(),
        dependency_outputs=(),
    )


def print_answer(model: str, llm_answer: LLMAnswer[AgentAnswer]) -> None:
    print(llm_answer.answer.model_dump_json(indent=2))
    print(f"model: {model}")
    usage = llm_answer.usage
    print(f"input tokens: {usage.input_tokens}, output tokens: {usage.output_tokens}")
    print(f"time: {usage.duration_ms} ms")


if __name__ == "__main__":
    main()
