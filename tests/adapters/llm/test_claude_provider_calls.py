"""The Claude provider making a call over HTTP, against a local server in place of the API."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
from pydantic import SecretStr

from app.adapters.llm.call_clock import MILLISECONDS_PER_SECOND
from app.adapters.llm.claude_provider import ClaudeProvider
from app.adapters.llm.errors import LLMOverloadedError
from app.domain.agent_output import AgentAnswer

OVERLOADED_API_DELAY_SECONDS = 0.02
END_OF_HTTP_HEADERS = b"\r\n\r\n"
OVERLOADED_HTTP_BODY = (
    b'{"type":"error","error":{"type":"overloaded_error","message":"Overloaded"}}'
)
OVERLOADED_HTTP_RESPONSE = (
    b"HTTP/1.1 529 Overloaded\r\n"
    b"content-type: application/json\r\n"
    b"content-length: %d\r\n"
    b"connection: close\r\n\r\n" % len(OVERLOADED_HTTP_BODY)
) + OVERLOADED_HTTP_BODY


async def test_a_call_that_gets_an_error_response_reports_its_time_and_no_tokens(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with overloaded_api_that_answers_after(OVERLOADED_API_DELAY_SECONDS) as api_url:
        monkeypatch.setenv("ANTHROPIC_BASE_URL", api_url)
        provider = ClaudeProvider(
            api_key=SecretStr("any-key"), model="any-model", max_output_tokens=100
        )

        with pytest.raises(LLMOverloadedError) as failure:
            await provider.generate_answer("A system prompt.", "A request.", AgentAnswer)
        await provider.aclose()

    assert failure.value.usage.input_tokens == 0
    assert failure.value.usage.output_tokens == 0
    assert failure.value.usage.duration_ms >= OVERLOADED_API_DELAY_SECONDS * MILLISECONDS_PER_SECOND


@asynccontextmanager
async def overloaded_api_that_answers_after(delay_seconds: float) -> AsyncIterator[str]:
    """A local HTTP server that answers every request with the API's "overloaded" status."""

    async def answer_overloaded(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        headers = await reader.readuntil(END_OF_HTTP_HEADERS)
        await reader.readexactly(_content_length_of(headers))
        await asyncio.sleep(delay_seconds)
        writer.write(OVERLOADED_HTTP_RESPONSE)
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(answer_overloaded, host="127.0.0.1", port=0)
    port = server.sockets[0].getsockname()[1]
    async with server:
        yield f"http://127.0.0.1:{port}"


def _content_length_of(headers: bytes) -> int:
    for header_line in headers.decode().split("\r\n"):
        name, _, value = header_line.partition(":")
        if name.lower() == "content-length":
            return int(value)
    return 0
