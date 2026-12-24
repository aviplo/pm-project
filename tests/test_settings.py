"""Settings come from environment variables, with defaults for what is not a secret."""

import pytest
from pydantic import ValidationError

from app.settings import Settings

DATABASE_URL = "postgresql+asyncpg://user:password@localhost:5432/database"


def test_non_secret_settings_have_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)

    settings = Settings()

    assert settings.app_env == "development"
    assert settings.log_level == "INFO"
    assert settings.anthropic_api_key.get_secret_value() == ""


def test_environment_variable_overrides_a_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")

    assert Settings().log_level == "DEBUG"


def test_secrets_do_not_appear_when_settings_are_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "key-that-must-not-leak")

    printed = repr(Settings())

    assert "key-that-must-not-leak" not in printed
    assert "password" not in printed


def test_the_limits_on_llm_calls_have_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_MAX_CONCURRENT_CALLS", raising=False)
    monkeypatch.delenv("LLM_CALL_TIMEOUT_SECONDS", raising=False)
    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)

    settings = Settings()

    assert settings.llm_max_concurrent_calls == 5
    assert settings.llm_call_timeout_seconds == 300


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("LLM_MAX_CONCURRENT_CALLS", "0"),
        ("LLM_MAX_CONCURRENT_CALLS", "-1"),
        ("LLM_CALL_TIMEOUT_SECONDS", "0"),
        ("LLM_MAX_OUTPUT_TOKENS", "0"),
        ("LLM_MAX_OUTPUT_TOKENS", "21001"),
    ],
)
def test_a_limit_on_llm_calls_outside_its_range_is_rejected(
    monkeypatch: pytest.MonkeyPatch, variable: str, value: str
) -> None:
    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)
    monkeypatch.setenv(variable, value)

    with pytest.raises(ValidationError):
        Settings()


def test_the_model_and_its_output_limit_have_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.delenv("LLM_MAX_OUTPUT_TOKENS", raising=False)
    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)

    settings = Settings()

    assert settings.llm_model == "claude-opus-5-5"
    assert settings.llm_max_output_tokens == 21000


def test_the_step_limit_of_a_plan_defaults_to_ten(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MAX_PLAN_STEPS", raising=False)
    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)

    assert Settings().max_plan_steps == 10
