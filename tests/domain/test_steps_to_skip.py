"""The failure policy: which steps are skipped when a step has failed for good."""

from app.domain.failure_policy import steps_to_skip_after_the_failure_of
from tests.domain.plan_steps import BLOG_POST_PLAN, step


def skipped_ids(failed_step_id: str) -> list[str]:
    return [
        skipped.id for skipped in steps_to_skip_after_the_failure_of(failed_step_id, BLOG_POST_PLAN)
    ]


def test_the_steps_that_depend_on_the_failed_step_directly_or_through_others_are_skipped() -> None:
    # step_3 needs step_1 itself; step_5 needs it only through step_3.
    assert skipped_ids("step_1") == ["step_3", "step_5"]


def test_a_step_that_does_not_depend_on_the_failed_step_is_not_skipped() -> None:
    # Steps 1, 2 and 3 are not built on step_4, and step_4 itself has failed, not been skipped.
    assert skipped_ids("step_4") == ["step_5"]


def test_nothing_is_skipped_when_no_step_depends_on_the_failed_step() -> None:
    assert skipped_ids("step_5") == []


def test_a_step_reached_by_two_paths_is_skipped_once_and_in_the_order_of_the_plan() -> None:
    diamond_plan = [
        step("step_1"),
        step("step_2", dependencies=("step_1",)),
        step("step_3", dependencies=("step_1",)),
        step("step_4", dependencies=("step_2", "step_3")),
    ]

    skipped = steps_to_skip_after_the_failure_of("step_1", diamond_plan)

    assert [skipped_step.id for skipped_step in skipped] == ["step_2", "step_3", "step_4"]
