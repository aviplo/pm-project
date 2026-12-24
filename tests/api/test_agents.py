"""The agents endpoint: which agents the service has and whether they can run."""

from httpx import AsyncClient, Response
from pydantic import SecretStr

from app.adapters.llm.fake_provider import FakeLLMProvider
from tests.support import running_service, settings_for_tests


async def test_the_four_agents_are_listed_with_their_actions(client: AsyncClient) -> None:
    response = await client.get("/agents")

    assert response.status_code == 200
    listed_agents = response.json()["agents"]
    assert [(agent["name"], agent["capabilities"]) for agent in listed_agents] == [
        ("research", ["search", "summarize"]),
        ("writing", ["compose", "edit", "format"]),
        ("analysis", ["analyze", "compare", "identify_patterns"]),
        ("code", ["generate", "explain", "debug"]),
    ]


async def test_every_agent_is_available_when_an_api_key_is_set(client: AsyncClient) -> None:
    response = await client.get("/agents")

    assert status_by_agent_in(response) == {
        "research": "available",
        "writing": "available",
        "analysis": "available",
        "code": "available",
    }


async def test_every_agent_is_unavailable_when_the_api_key_is_empty(database_url: str) -> None:
    settings = settings_for_tests(database_url, anthropic_api_key=SecretStr(""))
    async with running_service(settings, FakeLLMProvider(outcomes=[])) as service:
        response = await service.client.get("/agents")

    assert status_by_agent_in(response) == {
        "research": "unavailable",
        "writing": "unavailable",
        "analysis": "unavailable",
        "code": "unavailable",
    }


def status_by_agent_in(response: Response) -> dict[str, str]:
    return {agent["name"]: agent["status"] for agent in response.json()["agents"]}
