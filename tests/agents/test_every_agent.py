"""Every agent of the service, run through its public interface with a scripted fake provider."""

import pytest

from app.adapters.llm.fake_provider import FakeLLMProvider, ScriptedAnswer
from app.adapters.llm.provider import LLMAnswer
from app.agents.registry import AgentRegistry
from app.domain.agent_output import AgentAnswer
from app.domain.task import TaskConstraints
from app.errors import UnknownActionError

ACTIONS_BY_AGENT = {
    "research": ("search", "summarize"),
    "writing": ("compose", "edit", "format"),
    "analysis": ("analyze", "compare", "identify_patterns"),
    "code": ("generate", "explain", "debug"),
}
EVERY_AGENT_WITH_EVERY_ACTION = [
    (agent_name, action) for agent_name, actions in ACTIONS_BY_AGENT.items() for action in actions
]
ACTION_NO_AGENT_OFFERS = "translate"
ANSWER = ScriptedAnswer(
    content={"content": "Python is easier to read.", "sources": [], "confidence": 0.8},
    input_tokens=900,
    output_tokens=120,
)


async def run_step(
    provider: FakeLLMProvider, agent_name: str, action: str
) -> LLMAnswer[AgentAnswer]:
    agent = AgentRegistry(provider).find_agent(agent_name)
    return await agent.run(
        action=action,
        instruction="Compare Python and JavaScript for beginners.",
        constraints=TaskConstraints(),
        dependency_outputs=(),
    )


@pytest.mark.parametrize(("agent_name", "actions"), ACTIONS_BY_AGENT.items())
def test_each_agent_offers_its_actions(agent_name: str, actions: tuple[str, ...]) -> None:
    agent = AgentRegistry(FakeLLMProvider(outcomes=[])).find_agent(agent_name)

    assert agent.actions == actions


@pytest.mark.parametrize(("agent_name", "action"), EVERY_AGENT_WITH_EVERY_ACTION)
async def test_each_action_of_each_agent_returns_the_answer_of_the_model(
    agent_name: str, action: str
) -> None:
    llm_answer = await run_step(FakeLLMProvider(outcomes=[ANSWER]), agent_name, action)

    assert llm_answer.answer == AgentAnswer(
        content="Python is easier to read.", sources=[], confidence=0.8
    )
    assert llm_answer.usage.total_tokens == 1020


@pytest.mark.parametrize("agent_name", ACTIONS_BY_AGENT)
async def test_each_agent_refuses_an_action_it_does_not_offer_before_any_llm_call(
    agent_name: str,
) -> None:
    provider = FakeLLMProvider(outcomes=[ANSWER])

    with pytest.raises(UnknownActionError):
        await run_step(provider, agent_name, ACTION_NO_AGENT_OFFERS)

    assert provider.calls == []


@pytest.mark.parametrize(("agent_name", "action"), EVERY_AGENT_WITH_EVERY_ACTION)
async def test_the_system_prompt_of_each_agent_describes_each_of_its_actions(
    agent_name: str, action: str
) -> None:
    provider = FakeLLMProvider(outcomes=[ANSWER])

    await run_step(provider, agent_name, action)

    assert f"- {action}:" in provider.calls[0].system_prompt


@pytest.mark.parametrize("agent_name", ACTIONS_BY_AGENT)
async def test_the_system_prompt_of_each_agent_names_the_four_sections_of_a_request(
    agent_name: str,
) -> None:
    provider = FakeLLMProvider(outcomes=[ANSWER])

    await run_step(provider, agent_name, ACTIONS_BY_AGENT[agent_name][0])

    assert (
        "Each request has four sections: the action, the instruction, the constraints of the "
        "task, and the outputs of the steps this step depends on."
    ) in provider.calls[0].system_prompt


async def test_each_agent_has_its_own_system_prompt() -> None:
    provider = FakeLLMProvider(outcomes=[ANSWER] * len(ACTIONS_BY_AGENT))

    for agent_name, actions in ACTIONS_BY_AGENT.items():
        await run_step(provider, agent_name, actions[0])

    system_prompts = {call.system_prompt for call in provider.calls}
    assert len(system_prompts) == len(ACTIONS_BY_AGENT)
