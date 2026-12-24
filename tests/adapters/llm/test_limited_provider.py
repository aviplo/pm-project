"""The limits around every LLM call: how many run at once and how long one may take."""

import asyncio
from dataclasses import replace

import pytest

from app.adapters.llm.errors import LLMRateLimitedError, LLMTimedOutError
from app.adapters.llm.fake_provider import FakeLLMProvider, ScriptedAnswer
from app.adapters.llm.limited_provider import LimitedLLMProvider
from app.adapters.llm.provider import LLMAnswer
from app.agents.registry import AgentRegistry
from app.domain.agent_output import AgentAnswer
from app.domain.task import TaskConstraints

CALL_LIMIT = 5
CALLS_STARTED_TOGETHER = 12
TIMEOUT_NO_CALL_REACHES_SECONDS = 120
TIMEOUT_A_SLOW_CALL_EXCEEDS_SECONDS = 0.01
# A call that waits for a slot that is never freed would hang; this turns it into a failure.
WAIT_FOR_A_FREE_SLOT_SECONDS = 1

ANSWER_CONTENT = {"content": "Some text.", "sources": ["step_1"], "confidence": 0.9}
QUICK_ANSWER = ScriptedAnswer(content=ANSWER_CONTENT, input_tokens=10, output_tokens=10)
# Long enough for every call started together to overlap, short enough to keep the test fast.
BRIEFLY_SLOW_ANSWER = replace(QUICK_ANSWER, delay_seconds=0.02)
# An hour: far beyond any timeout or guard in these tests, so it only ends by being cut off.
NEVER_ENDING_ANSWER = replace(QUICK_ANSWER, delay_seconds=3600)


def limited(
    fake_provider: FakeLLMProvider,
    max_concurrent_calls: int = CALL_LIMIT,
    call_timeout_seconds: float = TIMEOUT_NO_CALL_REACHES_SECONDS,
) -> LimitedLLMProvider:
    return LimitedLLMProvider(fake_provider, max_concurrent_calls, call_timeout_seconds)


async def ask(provider: LimitedLLMProvider) -> LLMAnswer[AgentAnswer]:
    return await provider.generate_answer(
        system_prompt="You are a test.", user_prompt="Answer.", answer_type=AgentAnswer
    )


async def ask_next(provider: LimitedLLMProvider) -> LLMAnswer[AgentAnswer]:
    """Asks once more, and fails instead of hanging if no slot is free."""
    return await asyncio.wait_for(ask(provider), WAIT_FOR_A_FREE_SLOT_SECONDS)


async def test_an_answer_passes_through_unchanged_with_its_token_counts() -> None:
    fake_provider = FakeLLMProvider(
        outcomes=[
            ScriptedAnswer(
                content=ANSWER_CONTENT, input_tokens=1200, output_tokens=340, duration_ms=1840
            )
        ]
    )

    llm_answer = await ask(limited(fake_provider))

    assert llm_answer.answer == AgentAnswer(
        content="Some text.", sources=["step_1"], confidence=0.9
    )
    assert llm_answer.usage.input_tokens == 1200
    assert llm_answer.usage.output_tokens == 340
    assert llm_answer.usage.duration_ms == 1840
    assert fake_provider.calls[0].system_prompt == "You are a test."
    assert fake_provider.calls[0].user_prompt == "Answer."


async def test_an_agent_runs_through_the_limits_like_through_any_provider() -> None:
    limited_provider = limited(FakeLLMProvider(outcomes=[QUICK_ANSWER]))
    writing_agent = AgentRegistry(limited_provider).find_agent("writing")

    llm_answer = await writing_agent.run(
        action="compose",
        instruction="Write one sentence.",
        constraints=TaskConstraints(),
        dependency_outputs=(),
    )

    assert llm_answer.answer.content == "Some text."


async def test_no_more_calls_than_the_limit_run_at_the_same_time() -> None:
    fake_provider = FakeLLMProvider(outcomes=[BRIEFLY_SLOW_ANSWER] * CALLS_STARTED_TOGETHER)
    limited_provider = limited(fake_provider, max_concurrent_calls=CALL_LIMIT)

    all_calls = asyncio.gather(*(ask(limited_provider) for _ in range(CALLS_STARTED_TOGETHER)))
    answers = await asyncio.wait_for(all_calls, WAIT_FOR_A_FREE_SLOT_SECONDS)

    assert len(answers) == CALLS_STARTED_TOGETHER
    assert fake_provider.peak_concurrent_calls == CALL_LIMIT


async def test_a_call_slower_than_the_timeout_fails_with_a_timed_out_error() -> None:
    limited_provider = limited(
        FakeLLMProvider(outcomes=[NEVER_ENDING_ANSWER]),
        call_timeout_seconds=TIMEOUT_A_SLOW_CALL_EXCEEDS_SECONDS,
    )

    with pytest.raises(LLMTimedOutError) as raised:
        await ask(limited_provider)

    assert str(raised.value) == "The LLM call was cut off after 0.01 seconds"


async def test_a_call_that_was_cut_off_reports_how_long_it_ran_and_no_tokens() -> None:
    limited_provider = limited(
        FakeLLMProvider(outcomes=[NEVER_ENDING_ANSWER]),
        call_timeout_seconds=TIMEOUT_A_SLOW_CALL_EXCEEDS_SECONDS,
    )

    with pytest.raises(LLMTimedOutError) as raised:
        await ask(limited_provider)

    usage = raised.value.usage
    # The call cannot have been cut off before the timeout of 0.01 seconds had passed.
    assert usage.duration_ms >= 10
    assert (usage.input_tokens, usage.output_tokens) == (0, 0)


async def test_a_timeout_of_the_provider_itself_is_not_reported_as_our_cut_off() -> None:
    provider_timeout = TimeoutError("socket read timeout")
    limited_provider = limited(FakeLLMProvider(outcomes=[provider_timeout]))

    with pytest.raises(TimeoutError) as raised:
        await ask(limited_provider)

    assert raised.value is provider_timeout


async def test_a_call_that_timed_out_frees_its_slot_for_the_next_call() -> None:
    limited_provider = limited(
        FakeLLMProvider(outcomes=[NEVER_ENDING_ANSWER, QUICK_ANSWER]),
        max_concurrent_calls=1,
        call_timeout_seconds=TIMEOUT_A_SLOW_CALL_EXCEEDS_SECONDS,
    )
    with pytest.raises(LLMTimedOutError):
        await ask(limited_provider)

    llm_answer = await ask_next(limited_provider)

    assert llm_answer.answer.content == "Some text."


async def test_a_call_that_failed_frees_its_slot_for_the_next_call() -> None:
    limited_provider = limited(
        FakeLLMProvider(outcomes=[LLMRateLimitedError(), QUICK_ANSWER]), max_concurrent_calls=1
    )
    with pytest.raises(LLMRateLimitedError):
        await ask(limited_provider)

    llm_answer = await ask_next(limited_provider)

    assert llm_answer.answer.content == "Some text."


async def test_a_running_call_that_is_cancelled_frees_its_slot_for_the_next_call() -> None:
    fake_provider = FakeLLMProvider(outcomes=[NEVER_ENDING_ANSWER, QUICK_ANSWER])
    limited_provider = limited(fake_provider, max_concurrent_calls=1)
    running_call = asyncio.create_task(ask(limited_provider))
    await wait_until_a_call_started(fake_provider)

    running_call.cancel()

    with pytest.raises(asyncio.CancelledError):
        await running_call
    llm_answer = await ask_next(limited_provider)
    assert llm_answer.answer.content == "Some text."


async def test_a_call_cancelled_while_it_waits_for_a_slot_never_reaches_the_provider() -> None:
    fake_provider = FakeLLMProvider(outcomes=[BRIEFLY_SLOW_ANSWER, QUICK_ANSWER])
    limited_provider = limited(fake_provider, max_concurrent_calls=1)
    running_call = asyncio.create_task(ask(limited_provider))
    await wait_until_a_call_started(fake_provider)
    waiting_call = asyncio.create_task(ask(limited_provider))
    # One turn of the event loop, so the second call starts and reaches the wait for a slot.
    await asyncio.sleep(0)

    waiting_call.cancel()

    with pytest.raises(asyncio.CancelledError):
        await waiting_call
    await running_call
    assert len(fake_provider.calls) == 1
    llm_answer = await ask_next(limited_provider)
    assert llm_answer.answer.content == "Some text."


async def wait_until_a_call_started(fake_provider: FakeLLMProvider) -> None:
    while not fake_provider.calls:
        await asyncio.sleep(0)
