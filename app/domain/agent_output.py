"""What an agent returns for one step, in the format the assignment defines."""

from typing import Annotated

from pydantic import BaseModel, Field

from app.domain.step import StepStatus


class AgentAnswer(BaseModel):
    """The part of the output that the model writes."""

    content: Annotated[str, Field(min_length=1)]
    sources: list[str]
    confidence: Annotated[float, Field(ge=0, le=1)]


class AgentOutput(BaseModel):
    """The answer of the model plus what the code knows or measures about the call.

    Written out, it has exactly the keys of the assignment, in the assignment's order.
    """

    step_id: str
    agent: str
    status: StepStatus
    output: AgentAnswer
    tokens_used: int
    execution_time_ms: int

    # Kept for cost estimation, which prices input and output tokens differently. They are
    # left out when the output is written, because the assignment's format has no such keys.
    input_tokens: int = Field(exclude=True)
    output_tokens: int = Field(exclude=True)
