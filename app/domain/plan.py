"""A plan: the steps the planner chose for one task."""

from pydantic import BaseModel


class PlanStep(BaseModel):
    id: str
    agent: str
    action: str
    # What exactly the agent should do in this step.
    input: str
    # The ids of the steps whose outputs this step needs before it can start.
    dependencies: list[str]


class Plan(BaseModel):
    """What the planner answers: the steps, with no parallel groups. Those are computed in code."""

    steps: list[PlanStep]
