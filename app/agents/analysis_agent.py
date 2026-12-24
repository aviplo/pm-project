"""The analysis agent: reasons about material: what it shows, how options compare, what repeats."""

from app.agents.agent import AgentDefinition
from app.prompts.analysis import ANALYSIS_SYSTEM_PROMPT

ANALYSIS_AGENT = AgentDefinition(
    name="analysis",
    actions=("analyze", "compare", "identify_patterns"),
    system_prompt=ANALYSIS_SYSTEM_PROMPT,
)
