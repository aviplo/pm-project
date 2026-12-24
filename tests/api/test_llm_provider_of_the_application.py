"""How the application uses the LLM provider it is given: under limits, and closed at the end."""

from dataclasses import replace

from app.adapters.llm.fake_provider import FakeLLMProvider
from app.app import create_app
from app.settings import Settings
from tests.support import (
    ONE_STEP_PLAN_RESULT,
    ONE_STEP_PLAN_STEP_ANSWER,
    ONE_STEP_PLAN_STEPS,
    TEXT_OF_EVERY_SYNTHESIZER_REQUEST,
    planner_answer,
    running_service,
    settings_for_tests,
)

BRIEFLY_SLOW_PLAN = replace(planner_answer(ONE_STEP_PLAN_STEPS), delay_seconds=0.05)
TASKS_SUBMITTED_TOGETHER = 3
# Each task makes three calls: its planner call, the call of its one step and its
# synthesizer call.
LLM_CALLS_OF_ONE_TASK = 3
# Every request of a step has an action section, and no planner request has one.
TEXT_OF_EVERY_STEP_REQUEST = "<action>"


async def test_llm_calls_of_all_tasks_share_the_limit_of_the_settings(database_url: str) -> None:
    fake_llm_provider = FakeLLMProvider(outcomes=[BRIEFLY_SLOW_PLAN] * TASKS_SUBMITTED_TOGETHER)
    for _ in range(TASKS_SUBMITTED_TOGETHER):
        fake_llm_provider.queue_outcome_for_requests_containing(
            TEXT_OF_EVERY_STEP_REQUEST, ONE_STEP_PLAN_STEP_ANSWER
        )
        fake_llm_provider.queue_outcome_for_requests_containing(
            TEXT_OF_EVERY_SYNTHESIZER_REQUEST, ONE_STEP_PLAN_RESULT
        )
    settings = settings_for_tests(database_url, llm_max_concurrent_calls=1)

    async with running_service(settings, fake_llm_provider) as service:
        for _ in range(TASKS_SUBMITTED_TOGETHER):
            await service.client.post("/tasks", json={"goal": "Explain what a DAG is"})
        await service.wait_for_background_work()

    assert len(fake_llm_provider.calls) == TASKS_SUBMITTED_TOGETHER * LLM_CALLS_OF_ONE_TASK
    assert fake_llm_provider.peak_concurrent_calls == 1


async def test_the_application_closes_its_llm_provider_when_it_stops(database_url: str) -> None:
    fake_llm_provider = FakeLLMProvider(outcomes=[])

    async with running_service(settings_for_tests(database_url), fake_llm_provider):
        assert not fake_llm_provider.is_closed

    assert fake_llm_provider.is_closed


async def test_each_start_of_the_application_builds_its_own_provider(database_url: str) -> None:
    built_providers: list[FakeLLMProvider] = []

    def build_fake_provider(_settings: Settings) -> FakeLLMProvider:
        built_providers.append(FakeLLMProvider(outcomes=[]))
        return built_providers[-1]

    application = create_app(settings_for_tests(database_url), build_fake_provider)
    async with application.router.lifespan_context(application):
        pass
    async with application.router.lifespan_context(application):
        first_provider, second_provider = built_providers
        assert first_provider.is_closed
        assert not second_provider.is_closed
