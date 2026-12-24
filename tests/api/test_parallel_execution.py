"""Parallel execution: steps that depend on nothing are called at the same time, and never
more of them than the limit on simultaneous LLM calls allows."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Any

from httpx import AsyncClient

from app.adapters.llm.fake_provider import FakeLLMProvider
from tests.support import (
    PLANNER_CALLS,
    TEXT_OF_EVERY_SYNTHESIZER_REQUEST,
    planner_answer,
    read_the_task_once_the_step_is,
    running_service,
    settings_for_tests,
    status_by_step_id,
    step_answer,
    step_calls_made,
    synthesizer_answer,
    wait_until_the_provider_has_been_called,
)

TASK = {"goal": "Compare four programming languages"}
STEP_IDS_OF_FOUR_STEPS = ["step_1", "step_2", "step_3", "step_4"]
# Lower than the number of those steps, so the limit is what holds two of them back.
CALL_LIMIT = 2
RESULT = synthesizer_answer(
    "Each language has its place.",
    provenance=[{"step_id": "step_1", "contribution": "The facts about the first language."}],
)


def independent_steps(number_of_steps: int) -> list[dict[str, Any]]:
    """A plan in which no step depends on another, so all of them can start at once."""
    return [
        {
            "id": f"step_{number}",
            "agent": "research",
            "action": "search",
            "input": instruction_of_step(number),
            "dependencies": [],
        }
        for number in range(1, number_of_steps + 1)
    ]


def instruction_of_step(number: int) -> str:
    return f"Gather the facts about language number {number}."


def script_a_plan_whose_step_calls_stay_open(
    fake_llm_provider: FakeLLMProvider, number_of_steps: int, let_the_steps_finish: asyncio.Event
) -> None:
    """Every step call stays open until the test sets the event."""
    fake_llm_provider.queue_outcomes(planner_answer(independent_steps(number_of_steps)))
    for number in range(1, number_of_steps + 1):
        fake_llm_provider.queue_outcome_for_requests_containing(
            instruction_of_step(number),
            replace(
                step_answer(f"Facts about language {number}."), held_until=let_the_steps_finish
            ),
        )
    fake_llm_provider.queue_outcome_for_requests_containing(
        TEXT_OF_EVERY_SYNTHESIZER_REQUEST, RESULT
    )


async def test_parallel_steps_with_no_dependencies_are_called_at_the_same_time(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    let_the_steps_finish = asyncio.Event()
    script_a_plan_whose_step_calls_stay_open(
        fake_llm_provider, number_of_steps=2, let_the_steps_finish=let_the_steps_finish
    )
    submission = await client.post("/tasks", json=TASK)
    task_id = submission.json()["task_id"]

    # A step is marked `running` before its call gets a call slot, so only the provider
    # knows which calls are really in flight.
    planner_call_and_both_step_calls = PLANNER_CALLS + 2
    await wait_until_the_provider_has_been_called(
        fake_llm_provider, planner_call_and_both_step_calls
    )

    # Neither call has been released, so both are open at this moment.
    task_during_the_calls = (await client.get(f"/tasks/{task_id}")).json()
    assert status_by_step_id(task_during_the_calls) == {"step_1": "running", "step_2": "running"}
    assert fake_llm_provider.peak_concurrent_calls == 2

    let_the_steps_finish.set()
    await wait_for_background_work()
    finished_task = (await client.get(f"/tasks/{task_id}")).json()
    assert status_by_step_id(finished_task) == {"step_1": "completed", "step_2": "completed"}
    assert finished_task["status"] == "completed"


async def test_parallel_calls_never_exceed_the_limit_and_every_step_completes(
    database_url: str, fake_llm_provider: FakeLLMProvider
) -> None:
    let_the_steps_finish = asyncio.Event()
    script_a_plan_whose_step_calls_stay_open(
        fake_llm_provider,
        number_of_steps=len(STEP_IDS_OF_FOUR_STEPS),
        let_the_steps_finish=let_the_steps_finish,
    )
    settings = settings_for_tests(database_url, llm_max_concurrent_calls=CALL_LIMIT)

    async with running_service(settings, fake_llm_provider) as service:
        submission = await service.client.post("/tasks", json=TASK)
        task_id = submission.json()["task_id"]
        # A step is `running` from its start, also while it waits for a call slot. A step
        # asks for its slot within a few turns of the event loop after it is marked, and
        # reading the task once more takes far more turns than that. Nothing guarantees it:
        # a real wait added between the mark and the call would need a stronger signal here.
        for step_id in STEP_IDS_OF_FOUR_STEPS:
            await read_the_task_once_the_step_is(service.client, task_id, step_id, "running")
        task_during_the_calls = (await service.client.get(f"/tasks/{task_id}")).json()
        step_calls_during_the_wait = step_calls_made(fake_llm_provider)
        let_the_steps_finish.set()
        await service.wait_for_background_work()
        finished_task = (await service.client.get(f"/tasks/{task_id}")).json()

    assert set(status_by_step_id(task_during_the_calls).values()) == {"running"}
    assert step_calls_during_the_wait == CALL_LIMIT
    # The planner and the synthesizer each run alone, so the peak is that of the step calls.
    assert fake_llm_provider.peak_concurrent_calls == CALL_LIMIT
    assert status_by_step_id(finished_task) == dict.fromkeys(STEP_IDS_OF_FOUR_STEPS, "completed")
    assert finished_task["status"] == "completed"
