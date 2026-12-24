"""Response bodies for the plan of a task."""

from pydantic import BaseModel, ConfigDict

from app.domain.plan import PlanStep
from app.domain.step import StepStatus


class PlanStepDetails(PlanStep):
    """A step as the planner wrote it, with where it stands now."""

    model_config = ConfigDict(from_attributes=True)

    status: StepStatus
    # How many LLM calls the step has made; 0 for a step that has not finished.
    attempts: int


class PlanDetails(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    steps: list[PlanStepDetails]
    parallel_groups: list[list[str]]
