"""The log of the service: a task can be followed in it from its submission to its end."""

import logging
import re
from collections.abc import Awaitable, Callable, Iterator
from typing import Any

import pytest
from httpx import AsyncClient

from app.adapters.llm.errors import LLMRateLimitedError, LLMRefusedError
from app.adapters.llm.fake_provider import FakeLLMProvider
from app.infra.logging import APP_LOGGER_NAME, TaskOfTheLine
from tests.support import (
    API_KEY_OF_THE_TESTS,
    ONE_STEP_PLAN_RESULT,
    ONE_STEP_PLAN_STEP_ANSWER,
    ONE_STEP_PLAN_STEPS,
    PLANNER_CALLS,
    held_for_ever,
    planner_answer,
    submit_task,
    trace_entry_of,
    wait_until_the_provider_has_been_called,
)

GOAL = "Explain what a DAG is"
TASK = {"goal": GOAL}
OUTPUT_OF_THE_STEP = "A DAG is a graph with no cycles."
# Step 2 is built on step 1, so it never runs when step 1 fails.
CHAIN_PLAN_STEPS: list[dict[str, Any]] = [
    ONE_STEP_PLAN_STEPS[0],
    {
        "id": "step_2",
        "agent": "writing",
        "action": "compose",
        "input": "Shorten the text.",
        "dependencies": ["step_1"],
    },
]
A_MEASURED_TIME = re.compile(r"\d+ ms")


@pytest.fixture
def log(caplog: pytest.LogCaptureFixture) -> Iterator[pytest.LogCaptureFixture]:
    """Captures every line of the service, each with the task it names, as the real setup does."""
    task_of_the_line = TaskOfTheLine()
    caplog.handler.addFilter(task_of_the_line)
    caplog.set_level(logging.DEBUG, logger=APP_LOGGER_NAME)
    yield caplog
    caplog.handler.removeFilter(task_of_the_line)


def lines_of_the_task(log: pytest.LogCaptureFixture, task_id: str, level: int) -> list[str]:
    """The lines at that level that name the task, in order, with every measured time as `N ms`."""
    return [
        A_MEASURED_TIME.sub("N ms", record.getMessage())
        for record in log.records
        if record.levelno == level and getattr(record, "task_id", None) == task_id
    ]


async def test_a_completed_task_can_be_followed_in_the_log(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
    log: pytest.LogCaptureFixture,
) -> None:
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS), ONE_STEP_PLAN_STEP_ANSWER, ONE_STEP_PLAN_RESULT
    )

    task_id = await submit_task(client, TASK)
    await wait_for_background_work()

    assert lines_of_the_task(log, task_id, logging.INFO) == [
        "Task submitted (goal characters 21, output format markdown)",
        "Planning started",
        "Plan stored (steps 1, parallel groups 1)",
        "Planning finished in N ms",
        "Execution started",
        "Step step_1 started (agent writing, action compose)",
        "Step step_1 completed (attempts 1, input tokens 800, output tokens 200, N ms)",
        "Steps ended (total 1, completed 1, failed 0)",
        "Execution finished in N ms",
        "Synthesis started",
        "Task completed (result words 8)",
        "Synthesis finished in N ms",
    ]
    assert lines_of_the_task(log, task_id, logging.WARNING) == []


async def test_a_failed_step_and_its_failed_task_are_warnings_with_the_reason(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
    log: pytest.LogCaptureFixture,
) -> None:
    fake_llm_provider.queue_outcomes(planner_answer(CHAIN_PLAN_STEPS), LLMRefusedError())

    task_id = await submit_task(client, TASK)
    await wait_for_background_work()

    task = (await client.get(f"/tasks/{task_id}")).json()
    reason_of_the_step = trace_entry_of(task, "step_1")["error"]
    assert lines_of_the_task(log, task_id, logging.WARNING) == [
        "The LLM call failed (LLMRefusedError) and is not sent again: "
        "The model declined to answer the request",
        f"Step step_1 failed (attempts 1): {reason_of_the_step}",
        "Steps step_2 will not run, because step step_1 failed",
        f"The task failed: {task['error']}",
    ]


async def test_a_call_that_is_sent_again_is_a_warning_with_the_wait(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
    log: pytest.LogCaptureFixture,
) -> None:
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS),
        LLMRateLimitedError("Too many requests"),
        ONE_STEP_PLAN_STEP_ANSWER,
        ONE_STEP_PLAN_RESULT,
    )

    task_id = await submit_task(client, TASK)
    await wait_for_background_work()

    assert lines_of_the_task(log, task_id, logging.WARNING) == [
        "The LLM call failed (LLMRateLimitedError) and is sent again after about 5 seconds: "
        "Too many requests"
    ]
    assert (
        "Step step_1 completed (attempts 2, input tokens 800, output tokens 200, N ms)"
        in lines_of_the_task(log, task_id, logging.INFO)
    )


async def test_a_cancelled_task_is_logged_as_cancelled_and_not_as_a_problem(
    client: AsyncClient, fake_llm_provider: FakeLLMProvider, log: pytest.LogCaptureFixture
) -> None:
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS), held_for_ever(ONE_STEP_PLAN_STEP_ANSWER)
    )
    task_id = await submit_task(client, TASK)
    await wait_until_the_provider_has_been_called(fake_llm_provider, PLANNER_CALLS + 1)

    await client.post(f"/tasks/{task_id}/cancel")

    assert "Task cancelled (completed steps 0)" in lines_of_the_task(log, task_id, logging.INFO)
    assert [record for record in log.records if record.levelno >= logging.WARNING] == []


async def test_a_task_that_runs_out_of_time_is_logged_with_its_deadline_and_as_a_warning(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
    log: pytest.LogCaptureFixture,
) -> None:
    fake_llm_provider.queue_outcomes(held_for_ever(planner_answer(ONE_STEP_PLAN_STEPS)))

    task_id = await submit_task(client, {"goal": GOAL, "deadline": 1})
    await wait_for_background_work()

    assert "The task has a deadline (seconds 1)" in lines_of_the_task(log, task_id, logging.INFO)
    assert lines_of_the_task(log, task_id, logging.WARNING) == [
        "The task failed: The task did not finish before its deadline."
    ]


async def test_the_log_holds_no_text_of_a_task_and_no_api_key(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
    log: pytest.LogCaptureFixture,
) -> None:
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS), ONE_STEP_PLAN_STEP_ANSWER, ONE_STEP_PLAN_RESULT
    )

    await submit_task(client, TASK)
    await wait_for_background_work()

    # Every level is captured here, the details included.
    everything_logged = "\n".join(record.getMessage() for record in log.records)
    assert "Task completed" in everything_logged
    assert GOAL not in everything_logged
    assert OUTPUT_OF_THE_STEP not in everything_logged
    assert API_KEY_OF_THE_TESTS not in everything_logged
