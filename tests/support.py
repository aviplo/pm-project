"""Helpers shared by the API tests: a running service around a fake LLM provider, and answers."""

import asyncio
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from typing import Any

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import text

from app.adapters.llm.fake_provider import FakeLLMProvider, ScriptedAnswer
from app.adapters.llm.provider import LLMProvider
from app.app import create_app
from app.models.base import Base
from app.settings import Settings

# Any value that is not empty: with an empty key the service plans nothing.
API_KEY_OF_THE_TESTS = "api-key-of-the-tests"
ONE_STEP_PLAN_STEPS: list[dict[str, Any]] = [
    {
        "id": "step_1",
        "agent": "writing",
        "action": "compose",
        "input": "Write the text the goal asks for.",
        "dependencies": [],
    }
]

BLOG_POST_TASK = {
    "goal": "Write a blog post comparing Python and JavaScript for beginners",
    "constraints": {"max_words": 1500, "tone": "friendly"},
}
# The example plan of the assignment.
BLOG_POST_PLAN_STEPS: list[dict[str, Any]] = [
    {
        "id": "step_1",
        "agent": "research",
        "action": "search",
        "input": "Python advantages for beginners",
        "dependencies": [],
    },
    {
        "id": "step_2",
        "agent": "research",
        "action": "search",
        "input": "JavaScript advantages for beginners",
        "dependencies": [],
    },
    {
        "id": "step_3",
        "agent": "analysis",
        "action": "compare",
        "input": "Compare research findings",
        "dependencies": ["step_1", "step_2"],
    },
    {
        "id": "step_4",
        "agent": "code",
        "action": "generate",
        "input": "Simple code examples in both languages",
        "dependencies": [],
    },
    {
        "id": "step_5",
        "agent": "writing",
        "action": "compose",
        "input": "Write blog post from analysis and examples",
        "dependencies": ["step_3", "step_4"],
    },
]


# What one scripted call of each kind uses.
PLANNER_INPUT_TOKENS, PLANNER_OUTPUT_TOKENS = 2100, 450
STEP_INPUT_TOKENS, STEP_OUTPUT_TOKENS = 800, 200
SYNTHESIZER_INPUT_TOKENS, SYNTHESIZER_OUTPUT_TOKENS = 3000, 600
# No task has this id.
UNKNOWN_TASK_ID = "019b4c2e-7b1a-7c3d-9e4f-0a1b2c3d4e5f"


def planner_answer(steps: list[dict[str, Any]]) -> ScriptedAnswer:
    """What the planner "wrote": a plan with the given steps."""
    return ScriptedAnswer(
        content={"steps": steps},
        input_tokens=PLANNER_INPUT_TOKENS,
        output_tokens=PLANNER_OUTPUT_TOKENS,
    )


def step_answer(content: str, sources: Sequence[str] = ()) -> ScriptedAnswer:
    """What an agent "wrote" for one step."""
    return ScriptedAnswer(
        content={"content": content, "sources": list(sources), "confidence": 0.9},
        input_tokens=STEP_INPUT_TOKENS,
        output_tokens=STEP_OUTPUT_TOKENS,
    )


def synthesizer_answer(content: str, provenance: Sequence[dict[str, Any]]) -> ScriptedAnswer:
    """What the synthesizer "wrote": the final text, and where it says the text came from."""
    return ScriptedAnswer(
        content={"content": content, "provenance": list(provenance), "conflicts": []},
        input_tokens=SYNTHESIZER_INPUT_TOKENS,
        output_tokens=SYNTHESIZER_OUTPUT_TOKENS,
    )


# What the one step of `ONE_STEP_PLAN_STEPS` "wrote".
ONE_STEP_PLAN_STEP_ANSWER = step_answer("A DAG is a graph with no cycles.")
# A claim a synthesizer can make about that one output.
ONE_STEP_PLAN_PROVENANCE = [{"step_id": "step_1", "contribution": "The whole text."}]
# What the synthesizer "wrote" from that one output.
ONE_STEP_PLAN_RESULT = synthesizer_answer(
    "A DAG is a graph with no cycles.", provenance=ONE_STEP_PLAN_PROVENANCE
)
# Every request to the synthesizer has this section, and no other request has one.
TEXT_OF_EVERY_SYNTHESIZER_REQUEST = "<final_outputs>"
SECONDS_TO_WAIT_FOR_A_STEP = 5
# A call that keeps failing on a rate limit is made this often before its step fails.
ATTEMPTS_FOR_A_RATE_LIMIT = 3
# Every task makes one planner call before the calls of its steps, unless a plan is repaired.
PLANNER_CALLS = 1
# One planner call, the call of the one step and one synthesizer call.
LLM_CALLS_OF_A_ONE_STEP_TASK = 3
SECONDS_TO_WAIT_FOR_A_CALL = 5


async def submit_task(client: AsyncClient, task: dict[str, Any]) -> str:
    """Submits the task and returns its id."""
    task_id: str = (await client.post("/tasks", json=task)).json()["task_id"]
    return task_id


def held_for_ever(answer: ScriptedAnswer) -> ScriptedAnswer:
    """The same answer, never given: its call stays open until something cuts it."""
    return replace(answer, held_until=asyncio.Event())


async def wait_until_the_provider_has_been_called(
    fake_llm_provider: FakeLLMProvider, number_of_calls: int = 1
) -> None:
    """Returns once the fake provider has received that many calls; fails if it never does."""
    async with asyncio.timeout(SECONDS_TO_WAIT_FOR_A_CALL):
        while len(fake_llm_provider.calls) < number_of_calls:
            # Hands control to the code under test without waiting any real time.
            await asyncio.sleep(0)


def step_calls_made(fake_llm_provider: FakeLLMProvider) -> int:
    """The calls the provider received after the planner call, for a task that failed in a step
    or is still running its steps: no synthesizer call is among them."""
    return len(fake_llm_provider.calls) - PLANNER_CALLS


async def read_the_task_once_the_step_is(
    client: AsyncClient, task_id: str, step_id: str, status: str
) -> dict[str, Any]:
    """Reads the task again and again until that step has the status; fails if it never does."""
    async with asyncio.timeout(SECONDS_TO_WAIT_FOR_A_STEP):
        while True:
            task: dict[str, Any] = (await client.get(f"/tasks/{task_id}")).json()
            if task["plan"] is not None and status_by_step_id(task)[step_id] == status:
                return task


def status_by_step_id(task: dict[str, Any]) -> dict[str, str]:
    return {step["id"]: step["status"] for step in task["plan"]["steps"]}


def trace_entry_of(task_or_result: dict[str, Any], step_id: str) -> dict[str, Any]:
    """The entry of that step in the execution trace of a task or of its result."""
    entry_by_step_id = {entry["step_id"]: entry for entry in task_or_result["execution_trace"]}
    entry: dict[str, Any] = entry_by_step_id[step_id]
    return entry


def settings_for_tests(database_url: str, **overrides: Any) -> Settings:
    """Settings for the test database, with an API key unless the test overrides it."""
    values: dict[str, Any] = {
        "database_url": SecretStr(database_url),
        "anthropic_api_key": SecretStr(API_KEY_OF_THE_TESTS),
        **overrides,
    }
    return Settings(**values)


@dataclass
class RecordedWaits:
    """Stands in for the wait between two attempts of an LLM call: it records how long the
    service asked to wait and returns at once, so no test waits real time."""

    requested_seconds: list[float] = field(default_factory=list)
    # Lets a test hold a wait open until the moment it chooses, to read the task meanwhile.
    held_until: asyncio.Event | None = None
    # Set once the service has asked for its first wait.
    a_wait_was_requested: asyncio.Event = field(default_factory=asyncio.Event)

    async def wait(self, seconds: float) -> None:
        self.requested_seconds.append(seconds)
        self.a_wait_was_requested.set()
        if self.held_until is not None:
            await self.held_until.wait()


@dataclass(frozen=True)
class RunningService:
    application: FastAPI
    client: AsyncClient

    async def wait_for_background_work(self) -> None:
        """Returns when the background work of every submitted task has finished."""
        await self.application.state.task_runner.wait_until_idle()


@asynccontextmanager
async def running_service(
    settings: Settings, llm_provider: LLMProvider, waits: RecordedWaits | None = None
) -> AsyncIterator[RunningService]:
    """Starts the app in-process around the given provider. Every table is emptied afterwards."""
    async with running_service_built_by(settings, lambda _settings: llm_provider, waits) as service:
        yield service


@asynccontextmanager
async def service_started_again(
    service: RunningService, settings: Settings, llm_provider: LLMProvider
) -> AsyncIterator[RunningService]:
    """Stops the work of the running service, as a shutdown does, and starts the application
    a second time on the same database. This is what a restart of the server looks like."""
    await service.application.state.task_runner.stop()
    async with running_service(settings, llm_provider) as service_after_the_restart:
        yield service_after_the_restart


@asynccontextmanager
async def running_service_built_by(
    settings: Settings,
    build_llm_provider: Callable[[Settings], LLMProvider],
    waits: RecordedWaits | None = None,
) -> AsyncIterator[RunningService]:
    """Like `running_service`, for a test that needs the app to build its own provider."""
    # Never the real wait: a test that scripts a retried error would sleep for seconds.
    waits = waits or RecordedWaits()
    application = create_app(settings, build_llm_provider, wait_between_attempts=waits.wait)
    transport = ASGITransport(app=application)
    async with (
        application.router.lifespan_context(application),
        AsyncClient(transport=transport, base_url="http://test") as client,
    ):
        yield RunningService(application, client)
        # Stopped before the tables are emptied, so no background work writes into them after.
        await application.state.task_runner.stop()
        await _empty_all_tables(application)


async def _empty_all_tables(application: FastAPI) -> None:
    table_names = ", ".join(table.name for table in Base.metadata.sorted_tables)
    async with application.state.session_factory() as session:
        await session.execute(text(f"TRUNCATE TABLE {table_names}"))
        await session.commit()
