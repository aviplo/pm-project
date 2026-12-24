"""Typed application errors, raised below the routes."""

from uuid import UUID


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


class TaskAlreadyRunningError(Exception):
    """Background work was started for a task that already has some running."""

    def __init__(self, task_id: UUID) -> None:
        super().__init__(f"Task {task_id} already has background work running")


class PlanRejectedError(Exception):
    """Every plan the planner wrote for a task broke the rules of a plan."""

    def __init__(self, attempts: int, problems_of_last_plan: list[str]) -> None:
        super().__init__(
            f"The planner did not produce a valid plan in {attempts} attempts. "
            f"Problems of the last plan: {' '.join(problems_of_last_plan)}"
        )
