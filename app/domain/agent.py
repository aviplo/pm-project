"""The vocabulary of an agent."""

from dataclasses import dataclass
from enum import StrEnum


class AgentStatus(StrEnum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class AgentSummary:
    """What the service tells a client about one agent."""

    name: str
    actions: tuple[str, ...]
    status: AgentStatus
