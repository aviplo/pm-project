"""The agents use case: what the service tells a client about its agents."""

from app.agents.registry import AGENT_DEFINITIONS
from app.domain.agent import AgentStatus, AgentSummary
from app.settings import Settings


def list_agents(settings: Settings) -> list[AgentSummary]:
    # Every agent calls the same LLM with the same key, so they share one status.
    status = AgentStatus.AVAILABLE if settings.has_llm_api_key else AgentStatus.UNAVAILABLE
    return [
        AgentSummary(name=definition.name, actions=definition.actions, status=status)
        for definition in AGENT_DEFINITIONS
    ]
