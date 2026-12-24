"""Sequential execution: a plan in which each step depends on the one before it."""

from collections.abc import Awaitable, Callable
from typing import Any

from httpx import AsyncClient

from app.adapters.llm.fake_provider import FakeLLMProvider
from tests.support import planner_answer, step_answer, synthesizer_answer

TASK = {"goal": "Explain what a DAG is", "constraints": {"tone": "friendly"}}
CHAIN_PLAN_STEPS: list[dict[str, Any]] = [
    {
        "id": "step_1",
        "agent": "research",
        "action": "search",
        "input": "Gather the facts about directed acyclic graphs.",
        "dependencies": [],
    },
    {
        "id": "step_2",
        "agent": "analysis",
        "action": "analyze",
        "input": "Explain why such a graph can always be put in an order.",
        "dependencies": ["step_1"],
    },
    {
        "id": "step_3",
        "agent": "writing",
        "action": "compose",
        "input": "Write the explanation for a beginner.",
        "dependencies": ["step_2"],
    },
]


async def test_sequential_execution_runs_a_chain_of_steps_in_order_and_passes_each_output_on(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(
        planner_answer(CHAIN_PLAN_STEPS),
        step_answer("A DAG has directed edges and no cycle.", sources=["wikipedia.org"]),
        step_answer("With no cycle, some step always has nothing before it."),
        step_answer("A DAG is like a recipe: every step has a clear place."),
        synthesizer_answer(
            "A DAG is like a recipe: every step has a clear place.",
            provenance=[{"step_id": "step_3", "contribution": "The whole explanation."}],
        ),
    )

    submission = await client.post("/tasks", json=TASK)
    await wait_for_background_work()

    task = (await client.get(f"/tasks/{submission.json()['task_id']}")).json()
    assert task["status"] == "completed"
    assert task["error"] is None
    assert [step["status"] for step in task["plan"]["steps"]] == ["completed"] * 3
    _planner_call, first_call, second_call, third_call, _synthesizer_call = fake_llm_provider.calls
    assert (
        first_call.user_prompt
        == """\
<action>search</action>

<instruction>
Gather the facts about directed acyclic graphs.
</instruction>

<constraints>
{"tone":"friendly"}
</constraints>

<dependency_outputs>
This step depends on no earlier step, so there are no outputs here.
</dependency_outputs>"""
    )
    assert second_call.user_prompt.endswith("""\
<dependency_outputs>
<output step_id="step_1" agent="research">
<content>
A DAG has directed edges and no cycle.
</content>
<sources>["wikipedia.org"]</sources>
</output>
</dependency_outputs>""")
    assert third_call.user_prompt.endswith("""\
<dependency_outputs>
<output step_id="step_2" agent="analysis">
<content>
With no cycle, some step always has nothing before it.
</content>
<sources>[]</sources>
</output>
</dependency_outputs>""")
