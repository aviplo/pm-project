"""Response bodies for the list of agents."""

from pydantic import BaseModel, ConfigDict, Field

from app.domain.agent import AgentStatus


class AgentDetails(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    # The assignment's name for the actions an agent offers.
    capabilities: tuple[str, ...] = Field(validation_alias="actions")
    status: AgentStatus


class AgentList(BaseModel):
    agents: list[AgentDetails]
