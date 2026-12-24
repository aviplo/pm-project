"""Context passing of a long output: the step that depends on it receives a summary."""

from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Any

from httpx import AsyncClient

from app.adapters.llm.errors import LLMRateLimitedError, LLMRefusedError
from app.adapters.llm.fake_provider import FakeLLMProvider, ScriptedAnswer
from tests.support import (
    PLANNER_INPUT_TOKENS,
    PLANNER_OUTPUT_TOKENS,
    STEP_INPUT_TOKENS,
    STEP_OUTPUT_TOKENS,
    SYNTHESIZER_INPUT_TOKENS,
    SYNTHESIZER_OUTPUT_TOKENS,
    planner_answer,
    status_by_step_id,
    step_answer,
    submit_task,
    synthesizer_answer,
    trace_entry_of,
)

TASK = {"goal": "Explain what a DAG is"}
# Step 2 is built on step 1, so it is the step that receives the output of step 1.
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
        "agent": "writing",
        "action": "compose",
        "input": "Write the explanation for a beginner.",
        "dependencies": ["step_1"],
    },
]
LONGEST_OUTPUT_PASSED_ON_WHOLE = 20_000
# 26,004 characters, above the default limit.
LONG_OUTPUT = "A DAG fact. " * 2167
SOURCE_OF_THE_LONG_OUTPUT = "wikipedia.org"
SUMMARY = "A DAG has directed edges and no cycle."
SUMMARY_INPUT_TOKENS, SUMMARY_OUTPUT_TOKENS = 7000, 150
RESULT = synthesizer_answer(
    "A DAG is like a recipe.", provenance=[{"step_id": "step_2", "contribution": "All of it."}]
)
# Every request for a summary has this section, and no other request has one.
TEXT_OF_EVERY_SUMMARY_REQUEST = "<output_to_summarize"
# The order of the calls of a task whose one long output is summarized.
SUMMARY_CALL, CALL_OF_THE_SECOND_STEP = 2, 3
CALL_OF_THE_SECOND_STEP_WITH_NO_SUMMARY = 2


def summary_answer(content: str) -> ScriptedAnswer:
    """What the model "wrote" when it was asked to summarize an output."""
    return ScriptedAnswer(
        content={"content": content},
        input_tokens=SUMMARY_INPUT_TOKENS,
        output_tokens=SUMMARY_OUTPUT_TOKENS,
    )


async def test_a_long_output_reaches_the_next_step_as_a_labelled_summary_with_its_sources(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(
        planner_answer(CHAIN_PLAN_STEPS),
        step_answer(LONG_OUTPUT, sources=[SOURCE_OF_THE_LONG_OUTPUT]),
        summary_answer(SUMMARY),
        step_answer("A DAG is like a recipe."),
        RESULT,
    )

    task_id = await submit_task(client, TASK)
    await wait_for_background_work()

    task = (await client.get(f"/tasks/{task_id}")).json()
    assert task["status"] == "completed"
    assert LONG_OUTPUT in fake_llm_provider.calls[SUMMARY_CALL].user_prompt
    request_of_the_second_step = fake_llm_provider.calls[CALL_OF_THE_SECOND_STEP].user_prompt
    assert LONG_OUTPUT not in request_of_the_second_step
    assert (
        '<output step_id="step_1" agent="research" summary="true">\n'
        f"<content>\n{SUMMARY}\n</content>\n"
        f'<sources>["{SOURCE_OF_THE_LONG_OUTPUT}"]</sources>'
    ) in request_of_the_second_step


async def test_an_output_at_the_limit_reaches_the_next_step_in_full_without_a_summary_call(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    output_at_the_limit = "x" * LONGEST_OUTPUT_PASSED_ON_WHOLE
    fake_llm_provider.queue_outcomes(
        planner_answer(CHAIN_PLAN_STEPS),
        step_answer(output_at_the_limit),
        step_answer("A DAG is like a recipe."),
        RESULT,
    )

    task_id = await submit_task(client, TASK)
    await wait_for_background_work()

    task = (await client.get(f"/tasks/{task_id}")).json()
    assert task["status"] == "completed"
    # The planner, the two steps and the synthesizer, and nothing between them.
    assert len(fake_llm_provider.calls) == 4
    request_of_the_second_step = fake_llm_provider.calls[
        CALL_OF_THE_SECOND_STEP_WITH_NO_SUMMARY
    ].user_prompt
    assert output_at_the_limit in request_of_the_second_step
    assert 'summary="true"' not in request_of_the_second_step


async def test_the_synthesizer_and_the_trace_get_a_long_output_in_full(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    # The long output is the one the result is written from: no step depends on step 2.
    fake_llm_provider.queue_outcomes(
        planner_answer(CHAIN_PLAN_STEPS),
        step_answer("A DAG has no cycle."),
        step_answer(LONG_OUTPUT),
        RESULT,
    )

    task_id = await submit_task(client, TASK)
    await wait_for_background_work()

    task = (await client.get(f"/tasks/{task_id}")).json()
    assert task["status"] == "completed"
    request_of_the_synthesizer = fake_llm_provider.calls[-1].user_prompt
    assert LONG_OUTPUT in request_of_the_synthesizer
    assert 'summary="true"' not in request_of_the_synthesizer
    assert trace_entry_of(task, "step_2")["output"]["content"] == LONG_OUTPUT


async def test_the_tokens_of_a_summary_are_counted_in_the_task_and_not_in_a_step(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(
        planner_answer(CHAIN_PLAN_STEPS),
        step_answer(LONG_OUTPUT),
        summary_answer(SUMMARY),
        step_answer("A DAG is like a recipe."),
        RESULT,
    )

    task_id = await submit_task(client, TASK)
    await wait_for_background_work()

    result = (await client.get(f"/tasks/{task_id}/result")).json()
    tokens_of_one_step = STEP_INPUT_TOKENS + STEP_OUTPUT_TOKENS
    assert result["total_tokens"] == (
        PLANNER_INPUT_TOKENS
        + PLANNER_OUTPUT_TOKENS
        + tokens_of_one_step
        + SUMMARY_INPUT_TOKENS
        + SUMMARY_OUTPUT_TOKENS
        + tokens_of_one_step
        + SYNTHESIZER_INPUT_TOKENS
        + SYNTHESIZER_OUTPUT_TOKENS
    )
    step_that_received_the_summary = trace_entry_of(result, "step_2")
    assert step_that_received_the_summary["tokens_used"] == tokens_of_one_step
    assert step_that_received_the_summary["attempts"] == 1
    # What step 1 wrote stays readable in full, although step 2 received a summary of it.
    assert trace_entry_of(result, "step_1")["output"]["content"] == LONG_OUTPUT


async def test_a_summary_call_that_fails_fails_the_step_that_was_to_receive_it(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(
        planner_answer(CHAIN_PLAN_STEPS),
        step_answer(LONG_OUTPUT),
        LLMRefusedError(),
    )

    task_id = await submit_task(client, TASK)
    await wait_for_background_work()

    task = (await client.get(f"/tasks/{task_id}")).json()
    assert status_by_step_id(task) == {"step_1": "completed", "step_2": "failed"}
    failed_step = trace_entry_of(task, "step_2")
    assert failed_step["error"] == (
        "The output of step 'step_1' was too long. "
        "The summarizer call failed (LLMRefusedError): The model declined to answer the request"
    )
    # The step's own call was never sent.
    assert failed_step["attempts"] == 0
    assert task["status"] == "failed"


async def test_a_summary_with_no_words_fails_the_step_that_was_to_receive_it(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(
        planner_answer(CHAIN_PLAN_STEPS), step_answer(LONG_OUTPUT), summary_answer(" \n\t ")
    )

    task_id = await submit_task(client, TASK)
    await wait_for_background_work()

    task = (await client.get(f"/tasks/{task_id}")).json()
    assert status_by_step_id(task) == {"step_1": "completed", "step_2": "failed"}
    assert "(LLMInvalidAnswerError)" in trace_entry_of(task, "step_2")["error"]


async def test_a_step_stopped_before_its_own_call_shows_no_time_of_the_summaries(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    second_source = {**CHAIN_PLAN_STEPS[0], "id": "step_3"}
    receiver = {**CHAIN_PLAN_STEPS[1], "dependencies": ["step_1", "step_3"]}
    fake_llm_provider.queue_outcomes(
        planner_answer([CHAIN_PLAN_STEPS[0], second_source, receiver]),
        step_answer(LONG_OUTPUT),
        step_answer(LONG_OUTPUT),
        # The first summary takes time that can be measured, and the second one hits a bug.
        replace(summary_answer(SUMMARY), delay_seconds=0.05),
        RuntimeError("a bug in the service"),
    )

    task_id = await submit_task(client, TASK)
    await wait_for_background_work()

    task = (await client.get(f"/tasks/{task_id}")).json()
    stopped_step = trace_entry_of(task, "step_2")
    assert stopped_step["error"] == "The step stopped on an unexpected error in the service."
    assert stopped_step["attempts"] == 0
    assert stopped_step["execution_time_ms"] == 0


async def test_a_summary_call_that_hits_a_rate_limit_is_sent_again(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(
        planner_answer(CHAIN_PLAN_STEPS),
        step_answer(LONG_OUTPUT),
        LLMRateLimitedError("Too many requests"),
        summary_answer(SUMMARY),
        step_answer("A DAG is like a recipe."),
        RESULT,
    )

    task_id = await submit_task(client, TASK)
    await wait_for_background_work()

    task = (await client.get(f"/tasks/{task_id}")).json()
    assert task["status"] == "completed"
    # The attempts of a step count its own calls, not the calls of the summary it received.
    assert trace_entry_of(task, "step_2")["attempts"] == 1


async def test_an_output_that_two_steps_depend_on_is_summarized_for_each_of_them(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    second_receiver = {
        **CHAIN_PLAN_STEPS[1],
        "id": "step_3",
        "input": "Write a summary for an expert.",
    }
    fake_llm_provider.queue_outcomes(
        planner_answer([*CHAIN_PLAN_STEPS, second_receiver]), step_answer(LONG_OUTPUT), RESULT
    )
    # Steps 2 and 3 run at the same time, so each answer is bound to the request it is for.
    for _receiving_step in ("step_2", "step_3"):
        fake_llm_provider.queue_outcome_for_requests_containing(
            TEXT_OF_EVERY_SUMMARY_REQUEST, summary_answer(SUMMARY)
        )
    fake_llm_provider.queue_outcome_for_requests_containing(
        CHAIN_PLAN_STEPS[1]["input"], step_answer("A DAG is like a recipe.")
    )
    fake_llm_provider.queue_outcome_for_requests_containing(
        second_receiver["input"], step_answer("A DAG is a partial order.")
    )

    task_id = await submit_task(client, TASK)
    await wait_for_background_work()

    task = (await client.get(f"/tasks/{task_id}")).json()
    assert task["status"] == "completed"
    summary_calls = [
        call
        for call in fake_llm_provider.calls
        if TEXT_OF_EVERY_SUMMARY_REQUEST in call.user_prompt
    ]
    assert len(summary_calls) == 2
