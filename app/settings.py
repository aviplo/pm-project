"""The one settings module: every environment variable the service reads.

Values that are not secret have their default here. Secrets have no usable default and come
from the environment; locally docker compose passes them in from `.env`.
"""

from pydantic import Field, PositiveFloat, PositiveInt, SecretStr
from pydantic_settings import BaseSettings

# Above this the Claude SDK refuses a call that is not streamed, before sending it, and the
# service does not stream.
MOST_OUTPUT_TOKENS_WITHOUT_STREAMING = 21000


class Settings(BaseSettings):
    app_env: str = "development"
    log_level: str = "INFO"

    # One model for every role: the planner, the agents and the synthesizer.
    llm_model: str = "claude-opus-5-5"
    # The most tokens one answer may have, the model's reasoning included. The default is
    # the most the service can ask for: in a real run the synthesizer used 13,539 tokens,
    # most of them reasoning, which was too close to the earlier default of 16,000.
    llm_max_output_tokens: int = Field(
        default=MOST_OUTPUT_TOKENS_WITHOUT_STREAMING, gt=0, le=MOST_OUTPUT_TOKENS_WITHOUT_STREAMING
    )

    # Limits on LLM calls, shared by every caller in the service.
    # Positive only: with no slot at all, every call would wait forever without an error.
    llm_max_concurrent_calls: PositiveInt = 5
    # Positive only: a timeout of zero would cut every call off before it could answer.
    # In a real run the longest call, the synthesizer's, took 96 seconds.
    llm_call_timeout_seconds: PositiveFloat = 300

    # The longest output, in characters, that is passed to the next step as it is. A longer
    # one is passed on as a summary, so one long output cannot fill the next request.
    summary_threshold_characters: PositiveInt = 20_000

    # The most steps a plan may have; a longer plan is sent back to the planner.
    max_plan_steps: PositiveInt = 10

    # Secret because the URL carries the database password.
    database_url: SecretStr
    # Empty means no LLM call can succeed: the service starts, and its agents are unavailable.
    anthropic_api_key: SecretStr = SecretStr("")

    @property
    def has_llm_api_key(self) -> bool:
        return self.anthropic_api_key.get_secret_value() != ""
