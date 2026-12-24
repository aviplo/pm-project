"""Execution follows dependencies: a step starts when the steps it depends on have completed,
and receives their outputs only."""

from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Any

from httpx import AsyncClient

from app.adapters.llm.fake_provider import FakeLLMProvider, RecordedCall
from tests.support import (
    BLOG_POST_PLAN_STEPS,
    BLOG_POST_TASK,
    TEXT_OF_EVERY_SYNTHESIZER_REQUEST,
    planner_answer,
    read_the_task_once_the_step_is,
    status_by_step_id,
    step_answer,
    synthesizer_answer,
)

CODE_EXAMPLES_INSTRUCTION = "Simple code examples in both languages"
BLOG_POST_INSTRUCTION = "Write blog post from analysis and examples"
# One output per step of the plan, bound to the instruction of its step.
OUTPUT_BY_INSTRUCTION = {
    "Python advantages for beginners": step_answer(
        "Python reads like plain English.", sources=["python.org"]
    ),
    "JavaScript advantages for beginners": step_answer(
        "JavaScript runs in every browser.", sources=["developer.mozilla.org"]
    ),
    "Compare research findings": step_answer(
        "Python is simpler to read; JavaScript is everywhere."
    ),
    CODE_EXAMPLES_INSTRUCTION: step_answer("print('hi') and console.log('hi')"),
    BLOG_POST_INSTRUCTION: step_answer("Which language should you learn?"),
}
BLOG_POST_RESULT = synthesizer_answer(
    "Which language should you learn?",
    provenance=[{"step_id": "step_5", "contribution": "The whole post."}],
)


async def test_a_step_starts_when_its_dependencies_complete_without_waiting_for_other_steps(
    client: AsyncClient, fake_llm_provider: FakeLLMProvider
) -> None:
    # Step 4 is in the first parallel group with steps 1 and 2, and it never ends here.
    never_ending_code_examples = replace(
        OUTPUT_BY_INSTRUCTION[CODE_EXAMPLES_INSTRUCTION], delay_seconds=3600
    )
    script_the_blog_post_plan(
        fake_llm_provider,
        {**OUTPUT_BY_INSTRUCTION, CODE_EXAMPLES_INSTRUCTION: never_ending_code_examples},
    )

    submission = await client.post("/tasks", json=BLOG_POST_TASK)
    task_id = submission.json()["task_id"]

    task = await read_the_task_once_the_step_is(client, task_id, "step_3", "completed")
    assert task["status"] == "executing"
    assert status_by_step_id(task) == {
        "step_1": "completed",
        "step_2": "completed",
        "step_3": "completed",
        "step_4": "running",
        "step_5": "pending",
    }


async def test_a_step_receives_the_outputs_of_its_dependencies_only(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    script_the_blog_post_plan(fake_llm_provider, OUTPUT_BY_INSTRUCTION)

    await client.post("/tasks", json=BLOG_POST_TASK)
    await wait_for_background_work()

    # Step 5 depends on steps 3 and 4. Steps 1 and 2 also completed before it started.
    blog_post_call = the_call_with(fake_llm_provider, BLOG_POST_INSTRUCTION)
    assert blog_post_call.user_prompt.endswith("""\
<dependency_outputs>
<output step_id="step_3" agent="analysis">
<content>
Python is simpler to read; JavaScript is everywhere.
</content>
<sources>[]</sources>
</output>

<output step_id="step_4" agent="code">
<content>
print('hi') and console.log('hi')
</content>
<sources>[]</sources>
</output>
</dependency_outputs>""")
    assert "Python reads like plain English." not in blog_post_call.user_prompt
    assert "JavaScript runs in every browser." not in blog_post_call.user_prompt


def script_the_blog_post_plan(
    fake_llm_provider: FakeLLMProvider, output_by_instruction: dict[str, Any]
) -> None:
    fake_llm_provider.queue_outcomes(planner_answer(BLOG_POST_PLAN_STEPS))
    for instruction, output in output_by_instruction.items():
        fake_llm_provider.queue_outcome_for_requests_containing(instruction, output)
    fake_llm_provider.queue_outcome_for_requests_containing(
        TEXT_OF_EVERY_SYNTHESIZER_REQUEST, BLOG_POST_RESULT
    )


def the_call_with(fake_llm_provider: FakeLLMProvider, instruction: str) -> RecordedCall:
    (call,) = [
        call
        for call in fake_llm_provider.calls
        if f"<instruction>\n{instruction}\n" in call.user_prompt
    ]
    return call
