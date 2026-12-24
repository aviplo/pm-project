"""What an agent writes for one step."""

from typing import Annotated

from pydantic import BaseModel, Field


class AgentAnswer(BaseModel):
    """The part of a step's output that the model writes: the `output` of the assignment's format.

    The rest of that format (step id, agent, status, tokens, time) is known or measured by
    the code and stored on the step.
    """

    content: Annotated[str, Field(min_length=1)]
    sources: list[str]
    confidence: Annotated[float, Field(ge=0, le=1)]
