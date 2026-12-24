"""A restart of the server: the tasks it cut off end as failed, and the others are untouched."""

from app.adapters.llm.errors import LLMCallRejectedError
from app.adapters.llm.fake_provider import FakeLLMProvider
from tests.support import (
    ONE_STEP_PLAN_RESULT,
    ONE_STEP_PLAN_STEP_ANSWER,
    ONE_STEP_PLAN_STEPS,
    RunningService,
    held_for_ever,
    planner_answer,
    read_the_task_once_the_step_is,
    service_started_again,
    settings_for_tests,
    submit_task,
    trace_entry_of,
    wait_until_the_provider_has_been_called,
)

TASK = {"goal": "Explain what a DAG is"}
TASK_CUT_REASON = "The server restarted while the task was running."
STEP_CUT_REASON = "The server restarted before this step finished."
FIVE_MINUTES_IN_SECONDS = 300


async def test_a_restart_fails_the_tasks_it_cut_off_and_cancels_their_running_steps(
    service: RunningService, fake_llm_provider: FakeLLMProvider, database_url: str
) -> None:
    client = service.client
    # One task is cut while a step is running, one while it is being planned.
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS),
        held_for_ever(ONE_STEP_PLAN_STEP_ANSWER),
    )
    executing_task_id = await submit_task(client, TASK)
    await read_the_task_once_the_step_is(client, executing_task_id, "step_1", "running")
    fake_llm_provider.queue_outcomes(held_for_ever(planner_answer(ONE_STEP_PLAN_STEPS)))
    planning_task_id = await submit_task(client, TASK)
    calls_of_the_first_task_and_the_second_planner_call = 3
    await wait_until_the_provider_has_been_called(
        fake_llm_provider, calls_of_the_first_task_and_the_second_planner_call
    )
    statuses_before = {
        task_id: (await client.get(f"/tasks/{task_id}")).json()["status"]
        for task_id in (executing_task_id, planning_task_id)
    }

    settings = settings_for_tests(database_url)
    async with service_started_again(service, settings, fake_llm_provider) as restarted:
        executing_task = (await restarted.client.get(f"/tasks/{executing_task_id}")).json()
        planning_task = (await restarted.client.get(f"/tasks/{planning_task_id}")).json()

    assert statuses_before == {executing_task_id: "executing", planning_task_id: "planning"}
    for task in (executing_task, planning_task):
        assert task["status"] == "failed"
        assert task["error"] == TASK_CUT_REASON
    cut_step = trace_entry_of(executing_task, "step_1")
    assert cut_step["status"] == "cancelled"
    assert cut_step["error"] == STEP_CUT_REASON
    assert cut_step["output"] is None
    assert executing_task["progress"]["current_step"] is None


async def test_a_restart_fails_a_task_whose_work_had_not_begun(
    service: RunningService, fake_llm_provider: FakeLLMProvider, database_url: str
) -> None:
    # The work is stopped before it has written anything, so the task is still pending.
    task_id = await submit_task(service.client, TASK)

    settings = settings_for_tests(database_url)
    async with service_started_again(service, settings, fake_llm_provider) as restarted:
        task = (await restarted.client.get(f"/tasks/{task_id}")).json()

    assert fake_llm_provider.calls == []
    assert task["status"] == "failed"
    assert task["error"] == TASK_CUT_REASON
    assert task["plan"] is None


async def test_a_restart_leaves_the_tasks_that_had_ended_as_they_were(
    service: RunningService, fake_llm_provider: FakeLLMProvider, database_url: str
) -> None:
    client = service.client
    fake_llm_provider.queue_outcomes(
        planner_answer(ONE_STEP_PLAN_STEPS), ONE_STEP_PLAN_STEP_ANSWER, ONE_STEP_PLAN_RESULT
    )
    completed_task_id = await submit_task(client, TASK)
    await service.wait_for_background_work()
    fake_llm_provider.queue_outcomes(LLMCallRejectedError("The request was rejected"))
    failed_task_id = await submit_task(client, TASK)
    await service.wait_for_background_work()
    fake_llm_provider.queue_outcomes(held_for_ever(planner_answer(ONE_STEP_PLAN_STEPS)))
    cancelled_task_id = await submit_task(client, TASK)
    await client.post(f"/tasks/{cancelled_task_id}/cancel")
    task_ids = (completed_task_id, failed_task_id, cancelled_task_id)
    tasks_before = [(await client.get(f"/tasks/{task_id}")).json() for task_id in task_ids]

    settings = settings_for_tests(database_url)
    async with service_started_again(service, settings, fake_llm_provider) as restarted:
        tasks_after = [
            (await restarted.client.get(f"/tasks/{task_id}")).json() for task_id in task_ids
        ]

    assert [task["status"] for task in tasks_before] == ["completed", "failed", "cancelled"]
    assert tasks_after == tasks_before


async def test_a_restart_gives_a_task_with_a_deadline_the_reason_of_the_restart(
    service: RunningService, fake_llm_provider: FakeLLMProvider, database_url: str
) -> None:
    fake_llm_provider.queue_outcomes(held_for_ever(planner_answer(ONE_STEP_PLAN_STEPS)))
    task_id = await submit_task(service.client, {**TASK, "deadline": FIVE_MINUTES_IN_SECONDS})
    await wait_until_the_provider_has_been_called(fake_llm_provider)
    deadline_before = (await service.client.get(f"/tasks/{task_id}")).json()["deadline_at"]

    settings = settings_for_tests(database_url)
    async with service_started_again(service, settings, fake_llm_provider) as restarted:
        task = (await restarted.client.get(f"/tasks/{task_id}")).json()

    assert task["status"] == "failed"
    assert task["error"] == TASK_CUT_REASON
    assert task["deadline_at"] == deadline_before
