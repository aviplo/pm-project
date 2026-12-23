"""The agent registry: which agents the service has and what each one offers."""

import pytest

from app.adapters.llm.fake_provider import FakeLLMProvider
from app.agents.registry import AgentRegistry
from app.errors import UnknownAgentError


def test_the_writing_agent_is_found_by_name_with_its_actions() -> None:
    registry = AgentRegistry(FakeLLMProvider(outcomes=[]))

    writing_agent = registry.find_agent("writing")

    assert writing_agent.name == "writing"
    assert writing_agent.actions == ("compose", "edit", "format")


def test_a_name_that_no_agent_has_raises_a_typed_error() -> None:
    registry = AgentRegistry(FakeLLMProvider(outcomes=[]))

    with pytest.raises(UnknownAgentError):
        registry.find_agent("translation")
