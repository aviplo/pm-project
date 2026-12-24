"""The word limit of a result: a text above `max_words` goes back to the synthesizer."""

from collections.abc import Awaitable, Callable

import pytest
from httpx import AsyncClient

from app.adapters.llm.errors import LLMOverloadedError
from app.adapters.llm.fake_provider import FakeLLMProvider, ScriptedOutcome
from tests.support import (
    ONE_STEP_PLAN_PROVENANCE,
    ONE_STEP_PLAN_STEP_ANSWER,
    ONE_STEP_PLAN_STEPS,
    PLANNER_INPUT_TOKENS,
    PLANNER_OUTPUT_TOKENS,
    STEP_INPUT_TOKENS,
    STEP_OUTPUT_TOKENS,
    SYNTHESIZER_INPUT_TOKENS,
    SYNTHESIZER_OUTPUT_TOKENS,
    planner_answer,
    synthesizer_answer,
)

# An overload gets four attempts before the call counts as failed.
A_CALL_THAT_FAILS_AFTER_ITS_LAST_ATTEMPT = [LLMOverloadedError("Overloaded")] * 4
TASK = {"goal": "Say why Python is a good first language", "constraints": {"max_words": 5}}
EIGHT_WORD_RESULT = synthesizer_answer(
    "Python is a clear and friendly first language.", ONE_STEP_PLAN_PROVENANCE
)
FIVE_WORD_RESULT = synthesizer_answer("Python is a friendly language.", ONE_STEP_PLAN_PROVENANCE)


async def test_a_result_above_the_word_limit_is_repaired_in_a_fresh_call(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS),
        ONE_STEP_PLAN_STEP_ANSWER,
        EIGHT_WORD_RESULT,
        FIVE_WORD_RESULT,
    )

    submission = await client.post("/tasks", json=TASK)
    await wait_for_background_work()

    _planner_call, _step_call, first_call, repair_call = fake_llm_provider.calls
    assert repair_call.system_prompt == first_call.system_prompt
    assert (
        repair_call.user_prompt
        == first_call.user_prompt
        + """

<rejected_result>
Python is a clear and friendly first language.
</rejected_result>

The text in rejected_result was written for this task and is too long. It has 8 words, \
and max_words is 5. Remove at least 3 words, keep what matters most for the goal, and \
return the whole answer again."""
    )
    body = (await client.get(f"/tasks/{submission.json()['task_id']}/result")).json()
    assert body["status"] == "completed"
    assert body["result"]["content"] == "Python is a friendly language."
    assert body["result"]["word_count"] == 5
    # The planner, the step and both synthesizer calls.
    assert body["total_tokens"] == (
        PLANNER_INPUT_TOKENS
        + PLANNER_OUTPUT_TOKENS
        + STEP_INPUT_TOKENS
        + STEP_OUTPUT_TOKENS
        + 2 * (SYNTHESIZER_INPUT_TOKENS + SYNTHESIZER_OUTPUT_TOKENS)
    )


async def test_a_result_still_too_long_after_two_repairs_completes_with_its_real_word_count(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS),
        ONE_STEP_PLAN_STEP_ANSWER,
        *[EIGHT_WORD_RESULT] * 3,
    )

    submission = await client.post("/tasks", json=TASK)
    await wait_for_background_work()

    body = (await client.get(f"/tasks/{submission.json()['task_id']}/result")).json()
    assert body["status"] == "completed"
    assert body["result"]["word_count"] == 8
    planner_step_and_three_synthesizer_calls = 5
    assert len(fake_llm_provider.calls) == planner_step_and_three_synthesizer_calls


async def test_a_result_within_the_word_limit_needs_one_synthesizer_call(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS), ONE_STEP_PLAN_STEP_ANSWER, FIVE_WORD_RESULT
    )

    submission = await client.post("/tasks", json=TASK)
    await wait_for_background_work()

    body = (await client.get(f"/tasks/{submission.json()['task_id']}/result")).json()
    assert body["result"]["word_count"] == 5
    planner_step_and_one_synthesizer_call = 3
    assert len(fake_llm_provider.calls) == planner_step_and_one_synthesizer_call


@pytest.mark.parametrize(
    "calls_of_the_failed_repair",
    [
        pytest.param(
            A_CALL_THAT_FAILS_AFTER_ITS_LAST_ATTEMPT,
            id="a provider error on every attempt of the repair",
        ),
        pytest.param(
            [
                synthesizer_answer(
                    "Python is a friendly language.",
                    provenance=[{"step_id": "step_9", "contribution": "The whole text."}],
                )
            ],
            id="an answer that names a step the synthesizer was not given",
        ),
        pytest.param(
            [synthesizer_answer("", ONE_STEP_PLAN_PROVENANCE)], id="an answer with no content"
        ),
    ],
)
async def test_a_repair_that_fails_keeps_the_last_valid_result_and_completes_the_task(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
    calls_of_the_failed_repair: list[ScriptedOutcome],
) -> None:
    # A second repair, if one were tried, would find the five-word result and store it.
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS),
        ONE_STEP_PLAN_STEP_ANSWER,
        EIGHT_WORD_RESULT,
        *calls_of_the_failed_repair,
        FIVE_WORD_RESULT,
    )

    submission = await client.post("/tasks", json=TASK)
    await wait_for_background_work()

    body = (await client.get(f"/tasks/{submission.json()['task_id']}/result")).json()
    assert body["status"] == "completed"
    assert body["error"] is None
    assert body["result"]["content"] == "Python is a clear and friendly first language."
    assert body["result"]["word_count"] == 8
    # No further repair is tried after one has failed.
    planner_step_and_first_synthesizer_call = 3
    assert len(fake_llm_provider.calls) == (
        planner_step_and_first_synthesizer_call + len(calls_of_the_failed_repair)
    )


async def test_a_second_repair_that_fails_keeps_the_result_of_the_first_repair(
    client: AsyncClient,
    fake_llm_provider: FakeLLMProvider,
    wait_for_background_work: Callable[[], Awaitable[None]],
) -> None:
    six_word_result = synthesizer_answer(
        "Python is a clear, friendly language.", ONE_STEP_PLAN_PROVENANCE
    )
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS),
        ONE_STEP_PLAN_STEP_ANSWER,
        EIGHT_WORD_RESULT,
        six_word_result,
        *A_CALL_THAT_FAILS_AFTER_ITS_LAST_ATTEMPT,
    )

    submission = await client.post("/tasks", json=TASK)
    await wait_for_background_work()

    body = (await client.get(f"/tasks/{submission.json()['task_id']}/result")).json()
    assert body["status"] == "completed"
    assert body["result"]["content"] == "Python is a clear, friendly language."
    assert body["result"]["word_count"] == 6
