"""A partial result: a step failed, a final step still completed, and the task has a result."""

from collections.abc import Awaitable, Callable
from typing import Any

from httpx import AsyncClient

from app.adapters.llm.errors import LLMCallRejectedError
from app.adapters.llm.fake_provider import FakeLLMProvider
from tests.support import (
    TEXT_OF_EVERY_SYNTHESIZER_REQUEST,
    planner_answer,
    step_answer,
    synthesizer_answer,
)

TASK = {"goal": "Tell a beginner why Python is a good first language"}
FACTS_INSTRUCTION = "Gather the facts about Python."
MEANING_INSTRUCTION = "Explain what the facts mean for a beginner."
EXAMPLE_INSTRUCTION = "Write a hello world example in Python."
# Two final steps: nothing depends on step 2 or on step 3. Step 2 is built on step 1.
PLAN_STEPS: list[dict[str, Any]] = [
    {
        "id": "step_1",
        "agent": "research",
        "action": "search",
        "input": FACTS_INSTRUCTION,
        "dependencies": [],
    },
    {
        "id": "step_2",
        "agent": "analysis",
        "action": "analyze",
        "input": MEANING_INSTRUCTION,
        "dependencies": ["step_1"],
    },
    {
        "id": "step_3",
        "agent": "code",
        "action": "generate",
        "input": EXAMPLE_INSTRUCTION,
        "dependencies": [],
    },
]
RESULT_OF_THE_EXAMPLE_ALONE = synthesizer_answer(
    "Try print('hi').", provenance=[{"step_id": "step_3", "contribution": "The code example."}]
)


def synthesizer_requests(fake_llm_provider: FakeLLMProvider) -> list[str]:
    return [
        call.user_prompt
        for call in fake_llm_provider.calls
        if TEXT_OF_EVERY_SYNTHESIZER_REQUEST in call.user_prompt
    ]


async def test_partial_result_is_written_from_the_final_step_that_completed(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(planner_answer(PLAN_STEPS))
    fake_llm_provider.queue_outcome_for_requests_containing(
        FACTS_INSTRUCTION, LLMCallRejectedError("The request was rejected")
    )
    fake_llm_provider.queue_outcome_for_requests_containing(
        EXAMPLE_INSTRUCTION, step_answer("print('hi')")
    )
    fake_llm_provider.queue_outcome_for_requests_containing(
        TEXT_OF_EVERY_SYNTHESIZER_REQUEST, RESULT_OF_THE_EXAMPLE_ALONE
    )

    submission = await client.post("/tasks", json=TASK)
    task_id = submission.json()["task_id"]
    await wait_for_background_work()

    body = (await client.get(f"/tasks/{task_id}/result")).json()
    assert body["status"] == "completed"
    assert body["error"] is None
    assert body["result"]["content"] == "Try print('hi')."
    assert body["result"]["partial"] is True
    # The failed step and the step skipped because of it, in the plan's order.
    assert body["result"]["missing_steps"] == ["step_1", "step_2"]
    [synthesizer_request] = synthesizer_requests(fake_llm_provider)
    assert '<output step_id="step_3" agent="code">' in synthesizer_request
    assert "print('hi')" in synthesizer_request
    # Step 2 is the final step with no output; step 1 is not a final step, so it is not named.
    assert "<missing_steps>\nstep_2 (analysis)\n</missing_steps>" in synthesizer_request
    assert 'step_id="step_2"' not in synthesizer_request


async def test_partial_result_is_not_written_when_no_final_step_completed(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    # A chain: step 3 is the only final step, and it is skipped when step 2 fails.
    chain_steps = [
        PLAN_STEPS[0],
        PLAN_STEPS[1],
        {**PLAN_STEPS[2], "dependencies": ["step_2"]},
    ]
    fake_llm_provider.queue_outcomes(planner_answer(chain_steps))
    fake_llm_provider.queue_outcome_for_requests_containing(
        FACTS_INSTRUCTION, step_answer("Python reads like plain English.")
    )
    fake_llm_provider.queue_outcome_for_requests_containing(
        MEANING_INSTRUCTION, LLMCallRejectedError("The request was rejected")
    )

    submission = await client.post("/tasks", json=TASK)
    task_id = submission.json()["task_id"]
    await wait_for_background_work()

    body = (await client.get(f"/tasks/{task_id}/result")).json()
    assert body["status"] == "failed"
    assert body["error"] == (
        "Step 'step_2' failed. The agent call failed (LLMCallRejectedError): "
        "The request was rejected"
    )
    assert body["result"] is None
    assert synthesizer_requests(fake_llm_provider) == []
    # The output of the step that completed is still there to read.
    entry_by_step_id = {entry["step_id"]: entry for entry in body["execution_trace"]}
    assert entry_by_step_id["step_1"]["output"]["content"] == "Python reads like plain English."
    assert entry_by_step_id["step_3"]["status"] == "skipped"


async def test_partial_result_names_the_end_of_a_broken_chain_and_uses_the_other_final_step(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    # Steps 1, 2 and 3 are a chain that breaks in the middle; step 4 stands alone.
    steps_with_a_chain = [
        PLAN_STEPS[0],
        PLAN_STEPS[1],
        {
            "id": "step_3",
            "agent": "writing",
            "action": "compose",
            "input": "Write the recommendation.",
            "dependencies": ["step_2"],
        },
        {**PLAN_STEPS[2], "id": "step_4"},
    ]
    fake_llm_provider.queue_outcomes(planner_answer(steps_with_a_chain))
    fake_llm_provider.queue_outcome_for_requests_containing(
        FACTS_INSTRUCTION, step_answer("Python reads like plain English.")
    )
    fake_llm_provider.queue_outcome_for_requests_containing(
        MEANING_INSTRUCTION, LLMCallRejectedError("The request was rejected")
    )
    fake_llm_provider.queue_outcome_for_requests_containing(
        EXAMPLE_INSTRUCTION, step_answer("print('hi')")
    )
    fake_llm_provider.queue_outcome_for_requests_containing(
        TEXT_OF_EVERY_SYNTHESIZER_REQUEST,
        synthesizer_answer(
            "Try print('hi').",
            provenance=[{"step_id": "step_4", "contribution": "The code example."}],
        ),
    )

    submission = await client.post("/tasks", json=TASK)
    task_id = submission.json()["task_id"]
    await wait_for_background_work()

    body = (await client.get(f"/tasks/{task_id}/result")).json()
    assert body["status"] == "completed"
    assert body["error"] is None
    assert body["result"]["partial"] is True
    # Step 1 completed, so it is not missing, although nothing of it reached the result.
    assert body["result"]["missing_steps"] == ["step_2", "step_3"]
    [synthesizer_request] = synthesizer_requests(fake_llm_provider)
    assert "<missing_steps>\nstep_3 (writing)\n</missing_steps>" in synthesizer_request
    assert '<output step_id="step_4" agent="code">' in synthesizer_request
    # The output of step 1 is not a final output, so it is not passed on.
    assert "Python reads like plain English." not in synthesizer_request


async def test_partial_result_keys_say_that_a_result_of_a_task_with_no_failure_is_whole(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(planner_answer(PLAN_STEPS))
    fake_llm_provider.queue_outcome_for_requests_containing(
        FACTS_INSTRUCTION, step_answer("Python reads like plain English.")
    )
    fake_llm_provider.queue_outcome_for_requests_containing(
        MEANING_INSTRUCTION, step_answer("A beginner can read Python on day one.")
    )
    fake_llm_provider.queue_outcome_for_requests_containing(
        EXAMPLE_INSTRUCTION, step_answer("print('hi')")
    )
    fake_llm_provider.queue_outcome_for_requests_containing(
        TEXT_OF_EVERY_SYNTHESIZER_REQUEST, RESULT_OF_THE_EXAMPLE_ALONE
    )

    submission = await client.post("/tasks", json=TASK)
    task_id = submission.json()["task_id"]
    await wait_for_background_work()

    body = (await client.get(f"/tasks/{task_id}/result")).json()
    assert body["status"] == "completed"
    assert body["result"]["partial"] is False
    assert body["result"]["missing_steps"] == []
    [synthesizer_request] = synthesizer_requests(fake_llm_provider)
    assert "missing_steps" not in synthesizer_request


async def test_partial_result_is_not_replaced_by_raw_outputs_when_the_synthesizer_fails(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(planner_answer(PLAN_STEPS))
    fake_llm_provider.queue_outcome_for_requests_containing(
        FACTS_INSTRUCTION, LLMCallRejectedError("The request was rejected")
    )
    fake_llm_provider.queue_outcome_for_requests_containing(
        EXAMPLE_INSTRUCTION, step_answer("print('hi')")
    )
    fake_llm_provider.queue_outcome_for_requests_containing(
        TEXT_OF_EVERY_SYNTHESIZER_REQUEST, LLMCallRejectedError("The request was rejected")
    )

    submission = await client.post("/tasks", json=TASK)
    task_id = submission.json()["task_id"]
    await wait_for_background_work()

    body = (await client.get(f"/tasks/{task_id}/result")).json()
    assert body["status"] == "failed"
    assert body["result"] is None
    assert body["error"] == (
        "The synthesizer call failed (LLMCallRejectedError): The request was rejected"
    )
