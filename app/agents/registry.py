"""The agents the service has, each ready to run with the given LLM provider."""

from app.adapters.llm.provider import LLMProvider
from app.agents.agent import Agent
from app.agents.writing_agent import WRITING_AGENT
from app.errors import UnknownAgentError

AGENT_DEFINITIONS = (WRITING_AGENT,)


class AgentRegistry:
    def __init__(self, provider: LLMProvider) -> None:
        self._agents_by_name = {
            definition.name: Agent(definition, provider) for definition in AGENT_DEFINITIONS
        }

    def find_agent(self, name: str) -> Agent:
        agent = self._agents_by_name.get(name)
        if agent is None:
            raise UnknownAgentError(name)
        return agent
