"""The fake LLM provider: what a test can script, and what the fake reports back."""

import asyncio
from dataclasses import replace

import pytest

from app.adapters.llm.errors import LLMInvalidAnswerError
from app.adapters.llm.fake_provider import FakeLLMProvider, ScriptedAnswer
from app.adapters.llm.provider import LLMCallUsage
from app.domain.agent_output import AgentAnswer
from tests.support import step_answer

ANSWER_WITH_NO_CONTENT = {"content": "", "sources": [], "confidence": 0.5}


async def test_a_rejected_answer_keeps_the_tokens_and_the_time_of_its_call() -> None:
    provider = FakeLLMProvider(
        outcomes=[
            ScriptedAnswer(
                content=ANSWER_WITH_NO_CONTENT, input_tokens=900, output_tokens=40, duration_ms=1200
            )
        ]
    )

    with pytest.raises(LLMInvalidAnswerError) as rejection:
        await provider.generate_answer("A system prompt.", "A request.", AgentAnswer)

    assert rejection.value.usage == LLMCallUsage(
        input_tokens=900, output_tokens=40, duration_ms=1200
    )


async def test_an_outcome_bound_to_a_text_answers_the_request_that_contains_it() -> None:
    provider = FakeLLMProvider(outcomes=[step_answer("The next answer in line.")])
    provider.queue_outcome_for_requests_containing(
        "about Python", step_answer("The answer about Python.")
    )

    other_answer = await provider.generate_answer("A system prompt.", "Write.", AgentAnswer)
    python_answer = await provider.generate_answer(
        "A system prompt.", "Write about Python.", AgentAnswer
    )

    assert other_answer.answer.content == "The next answer in line."
    assert python_answer.answer.content == "The answer about Python."


async def test_an_answer_held_open_is_returned_only_once_the_test_lets_it_go() -> None:
    let_the_answer_go = asyncio.Event()
    held_answer = replace(step_answer("The answer."), held_until=let_the_answer_go)
    provider = FakeLLMProvider(outcomes=[held_answer])

    call = asyncio.create_task(provider.generate_answer("A system prompt.", "Write.", AgentAnswer))
    await asyncio.sleep(0)
    assert not call.done()

    let_the_answer_go.set()
    assert (await call).answer.content == "The answer."
