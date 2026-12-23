"""The one settings module: every environment variable the service reads.

Values that are not secret have their default here. Secrets have no usable default and come
from the environment; locally docker compose passes them in from `.env`.
"""

from pydantic import PositiveFloat, PositiveInt, SecretStr
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    app_env: str = "development"
    log_level: str = "INFO"

    # Limits on LLM calls, shared by every caller in the service.
    # Positive only: with no slot at all, every call would wait forever without an error.
    llm_max_concurrent_calls: PositiveInt = 5
    # Positive only: a timeout of zero would cut every call off before it could answer.
    llm_call_timeout_seconds: PositiveFloat = 120

    # Secret because the URL carries the database password.
    database_url: SecretStr
    # Empty means the service runs without real LLM calls.
    anthropic_api_key: SecretStr = SecretStr("")
