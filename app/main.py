"""Entry point: `uvicorn app.main:app` serves this object."""

from app.app import create_app

app = create_app()
