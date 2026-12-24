"""The code agent: writes, explains and repairs code."""

from app.agents.agent import AgentDefinition
from app.prompts.code import CODE_SYSTEM_PROMPT

CODE_AGENT = AgentDefinition(
    name="code",
    actions=("generate", "explain", "debug"),
    system_prompt=CODE_SYSTEM_PROMPT,
)
