"""The generated API docs: what a reviewer sees at /docs, read from /openapi.json."""

from typing import Any

import pytest
from httpx import AsyncClient

SCHEMA_REFERENCE_PREFIX = "#/components/schemas/"

# The task of the assignment, word for word.
EXAMPLE_TASK_OF_THE_ASSIGNMENT = {
    "goal": "Write a comparison blog post about Python vs JavaScript for beginners",
    "constraints": {"max_words": 1500, "tone": "friendly", "include_code_examples": True},
    "output_format": "markdown",
}


async def test_the_docs_name_the_service_and_say_what_it_does(client: AsyncClient) -> None:
    api_docs = await read_the_api_docs(client)

    assert api_docs["info"]["title"] == "Agent Orchestration Platform"
    assert api_docs["info"]["description"] == (
        "Plans a task into steps, runs each step with a specialised agent "
        "and writes one result with a trace of who produced what."
    )


@pytest.mark.parametrize(
    ("method", "path", "success_status", "response_model"),
    [
        ("post", "/tasks", "202", "TaskAccepted"),
        ("get", "/tasks/{task_id}", "200", "TaskDetails"),
        ("get", "/tasks/{task_id}/result", "200", "TaskResultDetails"),
        ("post", "/tasks/{task_id}/cancel", "200", "TaskCancelled"),
        ("get", "/agents", "200", "AgentList"),
    ],
)
async def test_each_endpoint_of_the_assignment_is_listed_with_its_response_model(
    client: AsyncClient, method: str, path: str, success_status: str, response_model: str
) -> None:
    api_docs = await read_the_api_docs(client)

    responses = api_docs["paths"][path][method]["responses"]
    assert model_of(responses[success_status]) == response_model


@pytest.mark.parametrize(
    ("method", "path", "documented_statuses"),
    [
        ("post", "/tasks", {"202", "422"}),
        ("get", "/tasks/{task_id}", {"200", "404", "422"}),
        ("get", "/tasks/{task_id}/result", {"200", "404", "422"}),
        ("post", "/tasks/{task_id}/cancel", {"200", "404", "409", "422"}),
        ("get", "/agents", {"200"}),
    ],
)
async def test_each_endpoint_documents_the_status_codes_it_can_answer(
    client: AsyncClient, method: str, path: str, documented_statuses: set[str]
) -> None:
    api_docs = await read_the_api_docs(client)

    assert set(api_docs["paths"][path][method]["responses"]) == documented_statuses


async def test_a_refused_request_is_documented_with_the_body_it_gets(
    client: AsyncClient,
) -> None:
    api_docs = await read_the_api_docs(client)

    responses_of_cancel = api_docs["paths"]["/tasks/{task_id}/cancel"]["post"]["responses"]
    assert model_of(responses_of_cancel["404"]) == "ErrorMessage"
    assert model_of(responses_of_cancel["409"]) == "ErrorMessage"


async def test_the_example_body_of_a_submission_is_the_task_of_the_assignment(
    client: AsyncClient,
) -> None:
    api_docs = await read_the_api_docs(client)

    examples = api_docs["components"]["schemas"]["TaskSubmission"]["examples"]
    assert examples == [EXAMPLE_TASK_OF_THE_ASSIGNMENT]


async def test_the_example_body_is_accepted_as_it_is(client: AsyncClient) -> None:
    api_docs = await read_the_api_docs(client)
    example = api_docs["components"]["schemas"]["TaskSubmission"]["examples"][0]

    response = await client.post("/tasks", json=example)

    assert response.status_code == 202


async def test_the_docs_say_that_a_deadline_is_in_seconds_with_an_example(
    client: AsyncClient,
) -> None:
    api_docs = await read_the_api_docs(client)

    description_of_the_endpoint = api_docs["paths"]["/tasks"]["post"]["description"]
    assert '{"goal": "Explain what a DAG is", "deadline": 600}' in description_of_the_endpoint
    assert "in seconds" in description_of_the_endpoint
    assert "in seconds" in documented_deadline_of(api_docs)["description"]


async def test_the_docs_show_the_bounds_of_a_deadline_and_that_null_is_allowed(
    client: AsyncClient,
) -> None:
    api_docs = await read_the_api_docs(client)

    assert documented_deadline_of(api_docs)["anyOf"] == [
        {"type": "integer", "minimum": 1, "maximum": 86400},
        {"type": "null"},
    ]


async def read_the_api_docs(client: AsyncClient) -> dict[str, Any]:
    response = await client.get("/openapi.json")
    assert response.status_code == 200
    api_docs: dict[str, Any] = response.json()
    return api_docs


def documented_deadline_of(api_docs: dict[str, Any]) -> dict[str, Any]:
    documented_field: dict[str, Any] = api_docs["components"]["schemas"]["TaskSubmission"][
        "properties"
    ]["deadline"]
    return documented_field


def model_of(documented_response: dict[str, Any]) -> str:
    reference: str = documented_response["content"]["application/json"]["schema"]["$ref"]
    return reference.removeprefix(SCHEMA_REFERENCE_PREFIX)
