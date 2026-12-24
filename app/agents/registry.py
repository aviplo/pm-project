"""The agents the service has, each ready to run with the given LLM provider."""

from app.adapters.llm.provider import LLMProvider
from app.agents.agent import Agent
from app.agents.analysis_agent import ANALYSIS_AGENT
from app.agents.code_agent import CODE_AGENT
from app.agents.research_agent import RESEARCH_AGENT
from app.agents.writing_agent import WRITING_AGENT
from app.errors import UnknownAgentError

AGENT_DEFINITIONS = (RESEARCH_AGENT, WRITING_AGENT, ANALYSIS_AGENT, CODE_AGENT)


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


def list_actions_by_agent() -> dict[str, tuple[str, ...]]:
    """What the planner may choose from. Needs no LLM provider."""
    return {definition.name: definition.actions for definition in AGENT_DEFINITIONS}
