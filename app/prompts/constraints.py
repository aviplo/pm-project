"""How the constraints of a task are written into a prompt, the same for every reader."""

from app.domain.task import TaskConstraints


def render_constraints(constraints: TaskConstraints) -> str:
    # Only the constraints the task really set; an unset one would read as a rule.
    return constraints.model_dump_json(exclude_none=True)
