"""The execution trace: what each finished step produced, in the assignment's output format."""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace
from typing import Any

import pytest
from httpx import AsyncClient

from app.adapters.llm.errors import LLMTimedOutError
from app.adapters.llm.fake_provider import FakeLLMProvider, ScriptedOutcome
from app.adapters.llm.provider import LLMCallUsage
from tests.support import (
    STEP_INPUT_TOKENS,
    STEP_OUTPUT_TOKENS,
    TEXT_OF_EVERY_SYNTHESIZER_REQUEST,
    planner_answer,
    read_the_task_once_the_step_is,
    step_answer,
    synthesizer_answer,
)

TASK = {"goal": "Show a beginner what Python looks like"}
PYTHON_FACTS_INSTRUCTION = "Gather the facts about Python."
HELLO_WORLD_INSTRUCTION = "Write a hello world example in Python."
# Two steps that do not depend on each other, so either can finish first.
PLAN_STEPS: list[dict[str, Any]] = [
    {
        "id": "step_1",
        "agent": "research",
        "action": "search",
        "input": PYTHON_FACTS_INSTRUCTION,
        "dependencies": [],
    },
    {
        "id": "step_2",
        "agent": "code",
        "action": "generate",
        "input": HELLO_WORLD_INSTRUCTION,
        "dependencies": [],
    },
]
TOKENS_OF_A_STEP_CALL = STEP_INPUT_TOKENS + STEP_OUTPUT_TOKENS
HELLO_WORLD_TIME_MS = 1500
HELLO_WORLD_ANSWER = replace(step_answer("print('hi')"), duration_ms=HELLO_WORLD_TIME_MS)
HELLO_WORLD_ENTRY = {
    "step_id": "step_2",
    "agent": "code",
    "status": "completed",
    "output": {"content": "print('hi')", "sources": [], "confidence": 0.9},
    "tokens_used": TOKENS_OF_A_STEP_CALL,
    "execution_time_ms": HELLO_WORLD_TIME_MS,
    "attempts": 1,
}
RESULT = synthesizer_answer(
    "Python reads like plain English: print('hi')",
    provenance=[
        {"step_id": "step_1", "contribution": "The description."},
        {"step_id": "step_2", "contribution": "The example."},
    ],
)


async def run_the_task_with_the_second_step_finishing_first(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> str:
    """Runs the task to its end and returns its id. Step 1 is held open until step 2 is done."""
    let_the_first_step_finish = asyncio.Event()
    python_facts = step_answer("Python reads like plain English.", sources=["python.org"])
    fake_llm_provider.queue_outcomes(planner_answer(PLAN_STEPS))
    fake_llm_provider.queue_outcome_for_requests_containing(
        PYTHON_FACTS_INSTRUCTION,
        replace(python_facts, duration_ms=2340, held_until=let_the_first_step_finish),
    )
    fake_llm_provider.queue_outcome_for_requests_containing(
        HELLO_WORLD_INSTRUCTION, HELLO_WORLD_ANSWER
    )
    fake_llm_provider.queue_outcome_for_requests_containing(
        TEXT_OF_EVERY_SYNTHESIZER_REQUEST, RESULT
    )
    submission = await client.post("/tasks", json=TASK)
    task_id: str = submission.json()["task_id"]
    await read_the_task_once_the_step_is(client, task_id, "step_2", "completed")
    let_the_first_step_finish.set()
    await wait_for_background_work()
    return task_id


async def test_the_trace_has_one_entry_per_finished_step_in_the_order_they_finished(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    task_id = await run_the_task_with_the_second_step_finishing_first(
        client, fake_llm_provider, wait_for_background_work
    )

    task = (await client.get(f"/tasks/{task_id}")).json()

    # The steps only: the planner and the synthesizer are not agents and have no entry.
    assert task["execution_trace"] == [
        HELLO_WORLD_ENTRY,
        {
            "step_id": "step_1",
            "agent": "research",
            "status": "completed",
            "output": {
                "content": "Python reads like plain English.",
                "sources": ["python.org"],
                "confidence": 0.9,
            },
            "tokens_used": TOKENS_OF_A_STEP_CALL,
            "execution_time_ms": 2340,
            "attempts": 1,
        },
    ]


async def test_the_result_of_a_task_returns_the_same_trace_as_the_task(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    task_id = await run_the_task_with_the_second_step_finishing_first(
        client, fake_llm_provider, wait_for_background_work
    )

    task = (await client.get(f"/tasks/{task_id}")).json()
    result = (await client.get(f"/tasks/{task_id}/result")).json()

    assert [entry["step_id"] for entry in result["execution_trace"]] == ["step_2", "step_1"]
    assert result["execution_trace"] == task["execution_trace"]


def timed_out_call() -> LLMTimedOutError:
    """A call that got no response: it has its real time and no tokens."""
    timed_out_error = LLMTimedOutError("The LLM call was cut off after 300 seconds")
    timed_out_error.usage = LLMCallUsage(input_tokens=0, output_tokens=0, duration_ms=300000)
    return timed_out_error


async def run_the_task_with_the_first_step_failing_first(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
    failed_calls: Sequence[ScriptedOutcome],
) -> str:
    """Runs the task to its end and returns its id. Step 2 is held open until step 1 has failed."""
    let_the_second_step_finish = asyncio.Event()
    fake_llm_provider.queue_outcomes(planner_answer(PLAN_STEPS))
    for failed_call in failed_calls:
        fake_llm_provider.queue_outcome_for_requests_containing(
            PYTHON_FACTS_INSTRUCTION, failed_call
        )
    fake_llm_provider.queue_outcome_for_requests_containing(
        HELLO_WORLD_INSTRUCTION,
        replace(HELLO_WORLD_ANSWER, held_until=let_the_second_step_finish),
    )
    submission = await client.post("/tasks", json=TASK)
    task_id: str = submission.json()["task_id"]
    await read_the_task_once_the_step_is(client, task_id, "step_1", "failed")
    let_the_second_step_finish.set()
    await wait_for_background_work()
    return task_id


# A response that arrived and was rejected: its tokens were used and its time was spent.
ANSWER_WITH_NO_CONTENT = replace(step_answer(""), duration_ms=1840)


@pytest.mark.parametrize(
    ("failed_calls", "tokens_used", "execution_time_ms", "attempts", "error"),
    [
        pytest.param(
            [ANSWER_WITH_NO_CONTENT],
            TOKENS_OF_A_STEP_CALL,
            1840,
            1,
            "The agent call failed (LLMInvalidAnswerError): "
            "The answer of the model does not fit what was asked for",
            id="a rejected response keeps its tokens and its time",
        ),
        pytest.param(
            # A timeout is sent again once, and the step shows the time of both calls.
            [timed_out_call(), timed_out_call()],
            0,
            600000,
            2,
            "The agent call failed (LLMTimedOutError): The LLM call was cut off after 300 seconds",
            id="calls with no response have their real time and no tokens",
        ),
    ],
)
async def test_the_entry_of_a_failed_step_has_no_output_an_error_and_the_numbers_of_its_call(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
    failed_calls: Sequence[ScriptedOutcome],
    tokens_used: int,
    execution_time_ms: int,
    attempts: int,
    error: str,
) -> None:
    task_id = await run_the_task_with_the_first_step_failing_first(
        client, fake_llm_provider, wait_for_background_work, failed_calls
    )

    task = (await client.get(f"/tasks/{task_id}")).json()

    # Only the failed entry has the key `error`.
    assert task["execution_trace"] == [
        {
            "step_id": "step_1",
            "agent": "research",
            "status": "failed",
            "output": None,
            "tokens_used": tokens_used,
            "execution_time_ms": execution_time_ms,
            "attempts": attempts,
            "error": error,
        },
        HELLO_WORLD_ENTRY,
    ]
