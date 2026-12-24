"""Planning that goes wrong: a repaired plan, or a task that ends as failed with a reason."""

from collections.abc import Awaitable, Callable
from typing import Any

from httpx import AsyncClient

from app.adapters.llm.errors import LLMRateLimitedError
from app.adapters.llm.fake_provider import FakeLLMProvider
from tests.support import (
    ONE_STEP_PLAN_RESULT,
    ONE_STEP_PLAN_STEP_ANSWER,
    ONE_STEP_PLAN_STEPS,
    PLANNER_INPUT_TOKENS,
    PLANNER_OUTPUT_TOKENS,
    planner_answer,
)

TASK = {"goal": "Explain what a DAG is", "constraints": {"tone": "friendly"}}
# The agent "translator" does not exist.
INVALID_STEPS: list[dict[str, Any]] = [
    {
        "id": "step_1",
        "agent": "translator",
        "action": "compose",
        "input": "Explain what a DAG is, for a beginner.",
        "dependencies": [],
    }
]
UNKNOWN_AGENT_PROBLEM = (
    "Step 'step_1' names the agent 'translator', which does not exist. "
    "The agents are: research, writing, analysis, code."
)


async def test_three_invalid_plans_in_a_row_end_the_task_as_failed_with_the_problems(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(*[planner_answer(INVALID_STEPS)] * 3)

    submission = await client.post("/tasks", json=TASK)
    await wait_for_background_work()

    task = (await client.get(f"/tasks/{submission.json()['task_id']}")).json()
    assert task["status"] == "failed"
    assert task["error"] == (
        "The planner did not produce a valid plan in 3 attempts. "
        f"Problems of the last plan: {UNKNOWN_AGENT_PROBLEM}"
    )
    assert task["plan"] is None
    assert len(fake_llm_provider.calls) == 3


async def test_an_invalid_plan_followed_by_a_valid_one_ends_with_the_valid_plan(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(
        planner_answer(INVALID_STEPS),
        planner_answer(ONE_STEP_PLAN_STEPS),
        ONE_STEP_PLAN_STEP_ANSWER,
        ONE_STEP_PLAN_RESULT,
    )

    submission = await client.post("/tasks", json=TASK)
    await wait_for_background_work()

    task = (await client.get(f"/tasks/{submission.json()['task_id']}")).json()
    assert task["status"] == "completed"
    assert task["error"] is None
    assert task["plan"]["steps"] == [
        {**ONE_STEP_PLAN_STEPS[0], "status": "completed", "attempts": 1}
    ]


async def test_a_repair_is_a_fresh_call_with_the_task_the_rejected_plan_and_its_problems(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(
        planner_answer(INVALID_STEPS),
        planner_answer(ONE_STEP_PLAN_STEPS),
        ONE_STEP_PLAN_STEP_ANSWER,
        ONE_STEP_PLAN_RESULT,
    )

    await client.post("/tasks", json=TASK)
    await wait_for_background_work()

    first_call, repair_call, _step_call, _synthesizer_call = fake_llm_provider.calls
    assert repair_call.system_prompt == first_call.system_prompt
    assert (
        repair_call.user_prompt
        == f"""\
<goal>
Explain what a DAG is
</goal>

<constraints>
{{"tone":"friendly"}}
</constraints>

<agents>
- research: search, summarize
- writing: compose, edit, format
- analysis: analyze, compare, identify_patterns
- code: generate, explain, debug
</agents>

<rejected_plan>
{{"steps":[{{"id":"step_1","agent":"translator","action":"compose",\
"input":"Explain what a DAG is, for a beginner.","dependencies":[]}}]}}
</rejected_plan>

<problems>
- {UNKNOWN_AGENT_PROBLEM}
</problems>

The plan in rejected_plan was written for this task and breaks the rules in the ways \
listed in problems. Write a corrected plan that fixes every problem."""
    )


async def test_a_provider_error_fails_the_task_after_its_last_attempt_and_names_the_last_error(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    # A rate limit gets three attempts. A fourth call would find the plan and go on.
    fake_llm_provider.queue_outcomes(
        LLMRateLimitedError("Too many requests"),
        LLMRateLimitedError("Too many requests again"),
        LLMRateLimitedError("Still too many requests"),
        planner_answer(ONE_STEP_PLAN_STEPS),
    )

    submission = await client.post("/tasks", json=TASK)
    await wait_for_background_work()

    task = (await client.get(f"/tasks/{submission.json()['task_id']}")).json()
    assert task["status"] == "failed"
    assert task["error"] == (
        "The planner call failed (LLMRateLimitedError): Still too many requests"
    )
    assert task["plan"] is None
    assert len(fake_llm_provider.calls) == 3


async def test_an_unexpected_error_during_planning_fails_the_task_without_its_details(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(RuntimeError("connection string postgres://user:password@db"))

    submission = await client.post("/tasks", json=TASK)
    await wait_for_background_work()

    task = (await client.get(f"/tasks/{submission.json()['task_id']}")).json()
    assert task["status"] == "failed"
    assert task["error"] == "Planning stopped on an unexpected error in the service."
    assert task["plan"] is None


async def test_every_planner_call_is_counted_in_the_token_totals_also_a_rejected_plan(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(*[planner_answer(INVALID_STEPS)] * 3)

    submission = await client.post("/tasks", json=TASK)
    await wait_for_background_work()

    body = (await client.get(f"/tasks/{submission.json()['task_id']}/result")).json()
    assert body["status"] == "failed"
    # Three planner calls, and no other call.
    assert body["total_input_tokens"] == 3 * PLANNER_INPUT_TOKENS
    assert body["total_output_tokens"] == 3 * PLANNER_OUTPUT_TOKENS
    assert body["total_tokens"] == 3 * (PLANNER_INPUT_TOKENS + PLANNER_OUTPUT_TOKENS)
