"""The writing agent: turns material into prose."""

from app.agents.agent import AgentDefinition
from app.prompts.writing import WRITING_SYSTEM_PROMPT

WRITING_AGENT = AgentDefinition(
    name="writing",
    actions=("compose", "edit", "format"),
    system_prompt=WRITING_SYSTEM_PROMPT,
)
