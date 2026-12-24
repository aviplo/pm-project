"""Entry point: `uvicorn app.main:app` serves this object."""

from app.adapters.llm.claude_provider import build_claude_provider
from app.app import create_app
from app.infra.logging import configure_logging
from app.settings import Settings

settings = Settings()
configure_logging(settings.log_level)
app = create_app(settings, build_claude_provider)
