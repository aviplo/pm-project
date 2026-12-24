"""The writing agent, run through its public interface with a scripted fake LLM provider."""

from dataclasses import replace
from typing import Any

import pytest

from app.adapters.llm.errors import LLMInvalidAnswerError, LLMRateLimitedError
from app.adapters.llm.fake_provider import FakeLLMProvider, ScriptedAnswer
from app.adapters.llm.provider import LLMAnswer, LLMProvider
from app.agents.agent import Agent
from app.agents.registry import AgentRegistry
from app.domain.agent_output import AgentAnswer
from app.domain.step_context import StepOutput
from app.domain.task import TaskConstraints
from app.errors import UnknownActionError

INSTRUCTION = "Write a short introduction that compares Python and JavaScript for beginners."
CONSTRAINTS = TaskConstraints(max_words=1500, tone="friendly")
WRITTEN_CONTENT = {
    "content": "Python and JavaScript are both good first languages.",
    "sources": ["step_1", "step_2"],
    "confidence": 0.85,
}


def scripted_answer(content: dict[str, Any] = WRITTEN_CONTENT) -> ScriptedAnswer:
    return ScriptedAnswer(content=content, input_tokens=1200, output_tokens=340)


def writing_agent_with(provider: LLMProvider) -> Agent:
    return AgentRegistry(provider).find_agent("writing")


async def run_step(
    agent: Agent, action: str = "compose", dependency_outputs: tuple[StepOutput, ...] = ()
) -> LLMAnswer[AgentAnswer]:
    return await agent.run(
        action=action,
        instruction=INSTRUCTION,
        constraints=CONSTRAINTS,
        dependency_outputs=dependency_outputs,
    )


@pytest.mark.parametrize("action", ["compose", "edit", "format"])
async def test_each_action_returns_the_answer_of_the_model(action: str) -> None:
    writing_agent = writing_agent_with(FakeLLMProvider(outcomes=[scripted_answer()]))

    llm_answer = await run_step(writing_agent, action)

    assert llm_answer.answer.content == "Python and JavaScript are both good first languages."
    assert llm_answer.answer.sources == ["step_1", "step_2"]
    assert llm_answer.answer.confidence == 0.85


@pytest.mark.parametrize(
    "malformed_content",
    [
        {"content": "Some text.", "sources": [], "confidence": 7},
        {"content": "", "sources": [], "confidence": 0.5},
        {"content": "Some text.", "confidence": 0.5},
    ],
    ids=["confidence above 1", "empty content", "no sources"],
)
async def test_an_answer_that_breaks_the_rules_of_the_output_is_rejected(
    malformed_content: dict[str, Any],
) -> None:
    provider = FakeLLMProvider(outcomes=[scripted_answer(malformed_content)])
    writing_agent = writing_agent_with(provider)

    with pytest.raises(LLMInvalidAnswerError):
        await run_step(writing_agent)


async def test_the_answer_comes_with_the_tokens_the_call_used() -> None:
    writing_agent = writing_agent_with(FakeLLMProvider(outcomes=[scripted_answer()]))

    llm_answer = await run_step(writing_agent)

    assert llm_answer.usage.input_tokens == 1200
    assert llm_answer.usage.output_tokens == 340
    assert llm_answer.usage.total_tokens == 1540


async def test_the_answer_comes_with_how_long_the_llm_call_took() -> None:
    answer_after_1840_ms = replace(scripted_answer(), duration_ms=1840)
    writing_agent = writing_agent_with(FakeLLMProvider(outcomes=[answer_after_1840_ms]))

    llm_answer = await run_step(writing_agent)

    assert llm_answer.usage.duration_ms == 1840


async def test_an_action_the_agent_does_not_offer_is_refused_before_any_llm_call() -> None:
    provider = FakeLLMProvider(outcomes=[scripted_answer()])
    writing_agent = writing_agent_with(provider)

    with pytest.raises(UnknownActionError):
        await run_step(writing_agent, action="search")

    assert provider.calls == []


async def test_the_user_message_has_a_tagged_section_for_each_part_of_the_request() -> None:
    provider = FakeLLMProvider(outcomes=[scripted_answer()])
    writing_agent = writing_agent_with(provider)

    await run_step(writing_agent)

    assert provider.calls[0].user_prompt == (
        "<action>compose</action>\n"
        "\n"
        "<instruction>\n"
        "Write a short introduction that compares Python and JavaScript for beginners.\n"
        "</instruction>\n"
        "\n"
        "<constraints>\n"
        '{"max_words":1500,"tone":"friendly"}\n'
        "</constraints>\n"
        "\n"
        "<dependency_outputs>\n"
        "This step depends on no earlier step, so there are no outputs here.\n"
        "</dependency_outputs>"
    )


async def test_the_user_message_holds_the_outputs_of_earlier_steps_with_their_sources() -> None:
    provider = FakeLLMProvider(outcomes=[scripted_answer()])
    writing_agent = writing_agent_with(provider)
    dependency_outputs = (
        StepOutput("step_1", "research", "Python reads like English.", ["python.org"]),
        StepOutput("step_4", "code", "print('hello')", []),
    )

    await run_step(writing_agent, dependency_outputs=dependency_outputs)

    assert provider.calls[0].user_prompt.endswith(
        "<dependency_outputs>\n"
        '<output step_id="step_1" agent="research">\n'
        "<content>\n"
        "Python reads like English.\n"
        "</content>\n"
        '<sources>["python.org"]</sources>\n'
        "</output>\n"
        "\n"
        '<output step_id="step_4" agent="code">\n'
        "<content>\n"
        "print('hello')\n"
        "</content>\n"
        "<sources>[]</sources>\n"
        "</output>\n"
        "</dependency_outputs>"
    )


async def test_the_system_prompt_is_the_same_for_every_call() -> None:
    provider = FakeLLMProvider(outcomes=[scripted_answer(), scripted_answer()])
    writing_agent = writing_agent_with(provider)

    await run_step(writing_agent, action="compose")
    await writing_agent.run(
        action="edit",
        instruction="Shorten the introduction.",
        constraints=TaskConstraints(),
        dependency_outputs=(),
    )

    first_call, second_call = provider.calls
    assert first_call.system_prompt == second_call.system_prompt
    assert "writing agent" in first_call.system_prompt
    assert first_call.user_prompt != second_call.user_prompt


async def test_an_error_of_the_provider_reaches_the_caller_unchanged() -> None:
    provider_error = LLMRateLimitedError()
    provider = FakeLLMProvider(outcomes=[provider_error])
    writing_agent = writing_agent_with(provider)

    with pytest.raises(LLMRateLimitedError) as raised:
        await run_step(writing_agent)

    assert raised.value is provider_error
    assert len(provider.calls) == 1
