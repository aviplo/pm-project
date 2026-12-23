"""Typed application errors, raised below the routes."""


class TaskNotFoundError(Exception):
    """The requested task does not exist."""


class UnknownActionError(Exception):
    """An agent was asked for an action it does not offer."""

    def __init__(self, agent_name: str, action: str) -> None:
        super().__init__(f"The {agent_name} agent has no action named {action!r}")


class UnknownAgentError(Exception):
    """No agent has the requested name."""

    def __init__(self, agent_name: str) -> None:
        super().__init__(f"There is no agent named {agent_name!r}")
