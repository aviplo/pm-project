"""Scheduling: which steps of a plan can start, and which can run at the same time."""

from app.domain.scheduling import compute_parallel_groups, steps_that_can_start
from tests.domain.plan_steps import step


def test_the_assignment_example_plan_gives_three_groups() -> None:
    steps = [
        step("step_1"),
        step("step_2"),
        step("step_3", dependencies=("step_1", "step_2")),
        step("step_4"),
        step("step_5", dependencies=("step_3", "step_4")),
    ]

    groups = compute_parallel_groups(steps)

    assert groups == [["step_1", "step_2", "step_4"], ["step_3"], ["step_5"]]


def test_steps_in_a_cycle_are_left_out_of_the_groups() -> None:
    steps = [
        step("step_1"),
        step("step_2", dependencies=("step_3",)),
        step("step_3", dependencies=("step_2",)),
    ]

    assert compute_parallel_groups(steps) == [["step_1"]]


def test_two_steps_with_one_id_are_each_placed_where_their_own_dependencies_allow() -> None:
    steps = [
        step("step_1", dependencies=("step_2",)),
        step("step_1"),
        step("step_2", dependencies=("step_1",)),
    ]

    assert compute_parallel_groups(steps) == [["step_1"], ["step_2"], ["step_1"]]


def test_a_step_can_start_when_every_step_it_depends_on_is_done() -> None:
    waiting_steps = [
        step("step_3", dependencies=("step_1", "step_2")),
        step("step_4"),
        step("step_5", dependencies=("step_3", "step_4")),
    ]

    startable_steps = steps_that_can_start(waiting_steps, done_ids={"step_1", "step_2"})

    assert [startable.id for startable in startable_steps] == ["step_3", "step_4"]


def test_a_step_waits_while_one_of_the_steps_it_depends_on_is_not_done() -> None:
    waiting_steps = [step("step_3", dependencies=("step_1", "step_2"))]

    assert steps_that_can_start(waiting_steps, done_ids={"step_1"}) == []
