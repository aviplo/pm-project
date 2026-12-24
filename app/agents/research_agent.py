"""The research agent: finds and sums up what is known about a topic."""

from app.agents.agent import AgentDefinition
from app.prompts.research import RESEARCH_SYSTEM_PROMPT

RESEARCH_AGENT = AgentDefinition(
    name="research",
    actions=("search", "summarize"),
    system_prompt=RESEARCH_SYSTEM_PROMPT,
)
