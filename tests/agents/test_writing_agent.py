"""The writing agent, run through its public interface with a scripted fake LLM provider."""

import asyncio
from typing import Any

import pytest
from pydantic import BaseModel

from app.adapters.llm.errors import LLMInvalidAnswerError, LLMRateLimitedError
from app.adapters.llm.fake_provider import FakeLLMProvider, ScriptedAnswer
from app.adapters.llm.provider import LLMAnswer, LLMProvider
from app.agents.agent import Agent
from app.agents.registry import AgentRegistry
from app.domain.agent_output import AgentOutput
from app.domain.task import TaskConstraints
from app.errors import UnknownActionError

STEP_ID = "step_3"
INSTRUCTION = "Write a short introduction that compares Python and JavaScript for beginners."
CONSTRAINTS = TaskConstraints(max_words=1500, tone="friendly")
WRITTEN_CONTENT = {
    "content": "Python and JavaScript are both good first languages.",
    "sources": ["step_1", "step_2"],
    "confidence": 0.85,
}
SLOW_CALL_MILLISECONDS = 50
SLOW_CALL_UPPER_BOUND_MILLISECONDS = 1000


def scripted_answer(content: dict[str, Any] = WRITTEN_CONTENT) -> ScriptedAnswer:
    return ScriptedAnswer(content=content, input_tokens=1200, output_tokens=340)


def writing_agent_with(provider: LLMProvider) -> Agent:
    return AgentRegistry(provider).find_agent("writing")


async def run_step(agent: Agent, action: str = "compose") -> AgentOutput:
    return await agent.run(
        step_id=STEP_ID, action=action, instruction=INSTRUCTION, constraints=CONSTRAINTS
    )


@pytest.mark.parametrize("action", ["compose", "edit", "format"])
async def test_each_action_returns_the_answer_of_the_model_as_a_completed_output(
    action: str,
) -> None:
    writing_agent = writing_agent_with(FakeLLMProvider(outcomes=[scripted_answer()]))

    output = await run_step(writing_agent, action)

    assert output.step_id == "step_3"
    assert output.agent == "writing"
    assert output.status == "completed"
    assert output.output.content == "Python and JavaScript are both good first languages."
    assert output.output.sources == ["step_1", "step_2"]
    assert output.output.confidence == 0.85


async def test_the_output_is_written_in_the_format_of_the_assignment() -> None:
    writing_agent = writing_agent_with(FakeLLMProvider(outcomes=[scripted_answer()]))

    output = await run_step(writing_agent)

    written_output = output.model_dump(mode="json")
    assert list(written_output) == [
        "step_id",
        "agent",
        "status",
        "output",
        "tokens_used",
        "execution_time_ms",
    ]
    assert list(written_output["output"]) == ["content", "sources", "confidence"]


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


async def test_the_output_reports_the_tokens_the_call_used() -> None:
    writing_agent = writing_agent_with(FakeLLMProvider(outcomes=[scripted_answer()]))

    output = await run_step(writing_agent)

    assert output.input_tokens == 1200
    assert output.output_tokens == 340
    assert output.tokens_used == 1540


async def test_the_output_reports_how_long_the_call_took() -> None:
    writing_agent = writing_agent_with(SlowProvider(outcomes=[scripted_answer()]))

    output = await run_step(writing_agent)

    assert SLOW_CALL_MILLISECONDS <= output.execution_time_ms < SLOW_CALL_UPPER_BOUND_MILLISECONDS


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
        "</constraints>"
    )


async def test_the_system_prompt_is_the_same_for_every_call() -> None:
    provider = FakeLLMProvider(outcomes=[scripted_answer(), scripted_answer()])
    writing_agent = writing_agent_with(provider)

    await run_step(writing_agent, action="compose")
    await writing_agent.run(
        step_id="step_4",
        action="edit",
        instruction="Shorten the introduction.",
        constraints=TaskConstraints(),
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


class SlowProvider(FakeLLMProvider):
    """Answers only after a known wait, so the measured time has a known lower bound."""

    async def generate_answer[AnswerType: BaseModel](
        self, system_prompt: str, user_prompt: str, answer_type: type[AnswerType]
    ) -> LLMAnswer[AnswerType]:
        await asyncio.sleep(SLOW_CALL_MILLISECONDS / 1000)
        return await super().generate_answer(system_prompt, user_prompt, answer_type)
