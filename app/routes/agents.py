"""Agent endpoints: list the agents the service has."""

from fastapi import APIRouter

from app.dependencies import SettingsDependency
from app.schemas.agent import AgentDetails, AgentList
from app.services import agent_service

router = APIRouter(prefix="/agents", tags=["agents"])


@router.get("")
async def list_agents(settings: SettingsDependency) -> AgentList:
    agents = agent_service.list_agents(settings)
    return AgentList(agents=[AgentDetails.model_validate(agent) for agent in agents])
