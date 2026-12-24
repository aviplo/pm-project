"""A step whose output the database refuses: only that step fails."""

from collections.abc import Awaitable, Callable
from typing import Any

from httpx import AsyncClient

from app.adapters.llm.fake_provider import FakeLLMProvider
from tests.support import (
    TEXT_OF_EVERY_SYNTHESIZER_REQUEST,
    planner_answer,
    status_by_step_id,
    step_answer,
    synthesizer_answer,
    trace_entry_of,
)

TASK = {"goal": "Compare Python and JavaScript"}
PYTHON_INSTRUCTION = "Gather the facts about Python."
JAVASCRIPT_INSTRUCTION = "Gather the facts about JavaScript."
# Two steps that do not depend on each other, so both are final steps.
PLAN_STEPS: list[dict[str, Any]] = [
    {
        "id": "step_1",
        "agent": "research",
        "action": "search",
        "input": PYTHON_INSTRUCTION,
        "dependencies": [],
    },
    {
        "id": "step_2",
        "agent": "research",
        "action": "search",
        "input": JAVASCRIPT_INSTRUCTION,
        "dependencies": [],
    },
]
# PostgreSQL does not store this character in a JSON column, so saving the output raises.
NUL_CHARACTER = "\x00"


async def test_a_step_whose_output_cannot_be_saved_fails_alone(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(planner_answer(PLAN_STEPS))
    fake_llm_provider.queue_outcome_for_requests_containing(
        PYTHON_INSTRUCTION, step_answer(f"Python reads like plain English.{NUL_CHARACTER}")
    )
    fake_llm_provider.queue_outcome_for_requests_containing(
        JAVASCRIPT_INSTRUCTION, step_answer("JavaScript runs in every browser.")
    )
    fake_llm_provider.queue_outcome_for_requests_containing(
        TEXT_OF_EVERY_SYNTHESIZER_REQUEST,
        synthesizer_answer(
            "JavaScript runs in every browser.",
            provenance=[{"step_id": "step_2", "contribution": "The whole text."}],
        ),
    )

    submission = await client.post("/tasks", json=TASK)
    task_id = submission.json()["task_id"]
    await wait_for_background_work()

    task = (await client.get(f"/tasks/{task_id}")).json()
    assert status_by_step_id(task) == {"step_1": "failed", "step_2": "completed"}
    unsaved_step = trace_entry_of(task, "step_1")
    assert unsaved_step["error"] == "The step's output could not be saved."
    # The call was made and paid for, although its answer is lost.
    assert unsaved_step["attempts"] == 1
    assert unsaved_step["tokens_used"] > 0
    # The other final step completed, so by the failure rules the task has a partial result.
    result = (await client.get(f"/tasks/{task_id}/result")).json()
    assert result["status"] == "completed"
    assert result["result"]["partial"] is True
    assert result["result"]["missing_steps"] == ["step_1"]
