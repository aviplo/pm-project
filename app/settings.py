"""The one settings module: every environment variable the service reads.

Values that are not secret have their default here. Secrets have no usable default and come
from the environment; locally docker compose passes them in from `.env`.
"""

from pydantic import SecretStr
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    app_env: str = "development"
    log_level: str = "INFO"

    # Secret because the URL carries the database password.
    database_url: SecretStr
    # Empty means the service runs without real LLM calls.
    anthropic_api_key: SecretStr = SecretStr("")
