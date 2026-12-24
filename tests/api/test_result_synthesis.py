"""Result synthesis: the outputs of the final steps become one result, read at `/result`."""

from collections.abc import Awaitable, Callable
from typing import Any

from httpx import AsyncClient

from app.adapters.llm.fake_provider import FakeLLMProvider
from tests.support import (
    PLANNER_INPUT_TOKENS,
    PLANNER_OUTPUT_TOKENS,
    STEP_INPUT_TOKENS,
    STEP_OUTPUT_TOKENS,
    SYNTHESIZER_INPUT_TOKENS,
    SYNTHESIZER_OUTPUT_TOKENS,
    TEXT_OF_EVERY_SYNTHESIZER_REQUEST,
    planner_answer,
    step_answer,
    synthesizer_answer,
)

TASK = {
    "goal": "Tell a beginner why Python is a good first language",
    "constraints": {"tone": "friendly"},
    "output_format": "markdown",
}
# Two final steps: nothing depends on step 2 or on step 3.
PLAN_STEPS: list[dict[str, Any]] = [
    {
        "id": "step_1",
        "agent": "research",
        "action": "search",
        "input": "Gather the facts about Python.",
        "dependencies": [],
    },
    {
        "id": "step_2",
        "agent": "analysis",
        "action": "analyze",
        "input": "Explain what the facts mean for a beginner.",
        "dependencies": ["step_1"],
    },
    {
        "id": "step_3",
        "agent": "code",
        "action": "generate",
        "input": "Write a hello world example in Python.",
        "dependencies": [],
    },
]
RESULT_CONTENT = "Python is a good first language. Try print('hi')."
WORDS_IN_RESULT_CONTENT = 8


def script_a_task_that_completes(fake_llm_provider: FakeLLMProvider) -> None:
    fake_llm_provider.queue_outcomes(planner_answer(PLAN_STEPS))
    fake_llm_provider.queue_outcome_for_requests_containing(
        "Gather the facts about Python.",
        step_answer("Python reads like plain English.", sources=["python.org"]),
    )
    fake_llm_provider.queue_outcome_for_requests_containing(
        "Explain what the facts mean for a beginner.",
        step_answer("A beginner can read Python on day one."),
    )
    fake_llm_provider.queue_outcome_for_requests_containing(
        "Write a hello world example in Python.", step_answer("print('hi')")
    )
    fake_llm_provider.queue_outcome_for_requests_containing(
        TEXT_OF_EVERY_SYNTHESIZER_REQUEST,
        synthesizer_answer(
            RESULT_CONTENT,
            provenance=[
                {"step_id": "step_2", "contribution": "The recommendation."},
                {"step_id": "step_3", "contribution": "The code example."},
            ],
        ),
    )


async def test_result_synthesis_combines_the_final_outputs_into_a_stored_result(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    script_a_task_that_completes(fake_llm_provider)

    submission = await client.post("/tasks", json=TASK)
    task_id = submission.json()["task_id"]
    await wait_for_background_work()

    response = await client.get(f"/tasks/{task_id}/result")
    assert response.status_code == 200
    body = response.json()
    assert body["task_id"] == task_id
    assert body["status"] == "completed"
    assert body["error"] is None
    assert body["result"] == {
        "content": RESULT_CONTENT,
        "format": "markdown",
        "word_count": WORDS_IN_RESULT_CONTENT,
        "provenance": [
            {
                "step_id": "step_2",
                "agent": "analysis",
                "contribution": "The recommendation.",
                "built_on": [{"step_id": "step_1", "agent": "research"}],
            },
            {
                "step_id": "step_3",
                "agent": "code",
                "contribution": "The code example.",
                "built_on": [],
            },
        ],
        "conflicts": [],
        # Every step completed, so nothing is missing from the result.
        "partial": False,
        "missing_steps": [],
    }
    # One planner call, the three steps and one synthesizer call.
    total_input_tokens = PLANNER_INPUT_TOKENS + 3 * STEP_INPUT_TOKENS + SYNTHESIZER_INPUT_TOKENS
    total_output_tokens = PLANNER_OUTPUT_TOKENS + 3 * STEP_OUTPUT_TOKENS + SYNTHESIZER_OUTPUT_TOKENS
    assert body["total_input_tokens"] == total_input_tokens
    assert body["total_output_tokens"] == total_output_tokens
    assert body["total_tokens"] == total_input_tokens + total_output_tokens
    assert isinstance(body["total_time_ms"], int)
    assert body["total_time_ms"] >= 0
    task = (await client.get(f"/tasks/{task_id}")).json()
    assert task["status"] == "completed"


async def test_the_synthesizer_receives_the_task_and_the_outputs_of_the_final_steps_only(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    script_a_task_that_completes(fake_llm_provider)

    await client.post("/tasks", json=TASK)
    await wait_for_background_work()

    # Step 1 completed too, but step 2 depends on it, so its output is not a final one.
    synthesizer_call = fake_llm_provider.calls[-1]
    assert (
        synthesizer_call.user_prompt
        == """\
<goal>
Tell a beginner why Python is a good first language
</goal>

<constraints>
{"tone":"friendly"}
</constraints>

<output_format>markdown</output_format>

<final_outputs>
<output step_id="step_2" agent="analysis">
<content>
A beginner can read Python on day one.
</content>
<sources>[]</sources>
</output>

<output step_id="step_3" agent="code">
<content>
print('hi')
</content>
<sources>[]</sources>
</output>
</final_outputs>"""
    )
