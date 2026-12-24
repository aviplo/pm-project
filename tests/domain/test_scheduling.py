"""Parallel groups: which steps of a plan can run at the same time."""

from app.domain.scheduling import compute_parallel_groups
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
