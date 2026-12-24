"""The service as production builds it, with the Claude provider. No call reaches the network."""

from pydantic import SecretStr

from app.adapters.llm.claude_provider import build_claude_provider
from tests.support import running_service_built_by, settings_for_tests


async def test_without_an_api_key_the_real_service_starts_and_fails_a_task_with_the_reason(
    database_url: str,
) -> None:
    settings = settings_for_tests(database_url, anthropic_api_key=SecretStr(""))

    async with running_service_built_by(settings, build_claude_provider) as service:
        health = await service.client.get("/health")
        submission = await service.client.post("/tasks", json={"goal": "Explain what a DAG is"})
        await service.wait_for_background_work()
        task = (await service.client.get(f"/tasks/{submission.json()['task_id']}")).json()

    assert health.status_code == 200
    assert task["status"] == "failed"
    assert task["error"] == (
        "The planner call failed (LLMCallRejectedError): ANTHROPIC_API_KEY is not set, "
        "so no LLM call can be made. Set it in .env and restart the service."
    )
