"""Entry point: `uvicorn app.main:app` serves this object."""

from app.app import create_app
from app.settings import Settings

app = create_app(Settings())
