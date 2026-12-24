"""Entry point: `uvicorn app.main:app` serves this object."""

from app.adapters.llm.claude_provider import build_claude_provider
from app.app import create_app
from app.settings import Settings

app = create_app(Settings(), build_claude_provider)
