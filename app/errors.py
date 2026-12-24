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


class TaskHasNoPlanError(Exception):
    """A stage that works on the plan of a task was started before the task had one."""

    def __init__(self, task_id: UUID) -> None:
        super().__init__(f"Task {task_id} has no plan")


class TaskFailedError(Exception):
    """A stage of a task's work ended in a way that fails the task.

    Its message is the reason a client reads on the task, so it holds nothing internal.
    """


class PlanRejectedError(Exception):
    """Every plan the planner wrote for a task broke the rules of a plan."""

    def __init__(self, attempts: int, problems_of_last_plan: list[str]) -> None:
        super().__init__(
            f"The planner did not produce a valid plan in {attempts} attempts. "
            f"Problems of the last plan: {' '.join(problems_of_last_plan)}"
        )


class OutputNotSummarizedError(Exception):
    """A long output could not be summarized for the step that was about to receive it.

    Its message is the reason a client reads on that step, so it holds nothing internal.
    """

    def __init__(self, step_id_of_the_output: str, reason: str) -> None:
        super().__init__(f"The output of step '{step_id_of_the_output}' was too long. {reason}")


class TaskAlreadyEndedError(Exception):
    """A change was asked of a task that is completed, failed or cancelled.

    A final status never changes. Its message is read by a client, so it holds nothing
    internal.
    """

    def __init__(self, status: str) -> None:
        super().__init__(f"The task has already ended with the status '{status}'.")
