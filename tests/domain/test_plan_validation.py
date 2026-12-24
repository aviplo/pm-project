"""Plan validation: everything wrong with a plan, as sentences the planner can read."""

from app.domain.plan import PlanStep
from app.domain.plan_validation import find_plan_problems
from tests.domain.plan_steps import step

ACTIONS_BY_AGENT = {
    "research": ("search", "summarize"),
    "writing": ("compose", "edit", "format"),
}
STEP_LIMIT = 10


def problems_of(*steps: PlanStep) -> list[str]:
    return find_plan_problems(steps, ACTIONS_BY_AGENT, STEP_LIMIT)


def test_a_valid_plan_has_no_problems() -> None:
    problems = problems_of(
        step("step_1"),
        step("step_2", agent="writing", action="compose", dependencies=("step_1",)),
    )

    assert problems == []


def test_a_plan_with_no_steps_is_reported() -> None:
    assert problems_of() == ["The plan has no steps."]


def test_a_plan_with_more_steps_than_the_limit_is_reported() -> None:
    three_steps = [step("step_1"), step("step_2"), step("step_3")]

    problems = find_plan_problems(three_steps, ACTIONS_BY_AGENT, max_steps=2)

    assert problems == ["The plan has 3 steps, and the limit is 2."]


def test_a_plan_with_exactly_the_limit_of_steps_is_valid() -> None:
    two_steps = [step("step_1"), step("step_2")]

    assert find_plan_problems(two_steps, ACTIONS_BY_AGENT, max_steps=2) == []


def test_two_steps_with_the_same_id_are_reported() -> None:
    problems = problems_of(step("step_1"), step("step_2"), step("step_1"))

    assert problems == ["The step id 'step_1' is used by 2 steps; every step needs its own id."]


def test_a_step_whose_agent_does_not_exist_is_reported() -> None:
    problems = problems_of(step("step_1", agent="translator", action="search"))

    assert problems == [
        "Step 'step_1' names the agent 'translator', which does not exist. "
        "The agents are: research, writing."
    ]


def test_a_step_whose_action_its_agent_does_not_offer_is_reported() -> None:
    problems = problems_of(step("step_1", agent="research", action="compose"))

    assert problems == [
        "Step 'step_1' asks the agent 'research' for the action 'compose', which it does not "
        "offer. Its actions are: search, summarize."
    ]


def test_a_dependency_on_a_step_that_is_not_in_the_plan_is_reported() -> None:
    problems = problems_of(step("step_1"), step("step_2", dependencies=("step_1", "step_9")))

    assert problems == ["Step 'step_2' depends on 'step_9', which is not a step in the plan."]


def test_a_cycle_is_reported_for_each_step_in_it() -> None:
    problems = problems_of(
        step("step_1"),
        step("step_2", dependencies=("step_3",)),
        step("step_3", dependencies=("step_2",)),
    )

    assert problems == [
        "Step 'step_2' can never start: it is in a dependency cycle, or waits for a step that is.",
        "Step 'step_3' can never start: it is in a dependency cycle, or waits for a step that is.",
    ]


def test_a_step_that_depends_on_itself_is_reported() -> None:
    problems = problems_of(step("step_1", dependencies=("step_1",)))

    assert problems == ["Step 'step_1' depends on itself."]


def test_a_plan_with_several_problems_reports_all_of_them() -> None:
    problems = problems_of(
        step("step_1", agent="translator"),
        step("step_1", agent="research", action="compose"),
        step("step_2", dependencies=("step_9",)),
        step("step_3", dependencies=("step_4",)),
        step("step_4", dependencies=("step_3",)),
    )

    assert problems == [
        "The step id 'step_1' is used by 2 steps; every step needs its own id.",
        "Step 'step_1' names the agent 'translator', which does not exist. "
        "The agents are: research, writing.",
        "Step 'step_1' asks the agent 'research' for the action 'compose', which it does not "
        "offer. Its actions are: search, summarize.",
        "Step 'step_2' depends on 'step_9', which is not a step in the plan.",
        "Step 'step_3' can never start: it is in a dependency cycle, or waits for a step that is.",
        "Step 'step_4' can never start: it is in a dependency cycle, or waits for a step that is.",
    ]


def test_a_step_that_no_other_step_depends_on_is_valid() -> None:
    problems = problems_of(step("step_1"), step("step_2"), step("step_3"))

    assert problems == []


def test_a_step_that_waits_for_a_cycle_is_reported_with_it() -> None:
    problems = problems_of(
        step("step_1", dependencies=("step_2",)),
        step("step_2", dependencies=("step_1",)),
        step("step_3", dependencies=("step_2",)),
    )

    assert problems == [
        "Step 'step_1' can never start: it is in a dependency cycle, or waits for a step that is.",
        "Step 'step_2' can never start: it is in a dependency cycle, or waits for a step that is.",
        "Step 'step_3' can never start: it is in a dependency cycle, or waits for a step that is.",
    ]


def test_steps_that_share_an_id_and_can_never_start_are_reported_once() -> None:
    problems = problems_of(
        step("step_1", dependencies=("step_2",)),
        step("step_1", dependencies=("step_2",)),
        step("step_2", dependencies=("step_1",)),
    )

    assert problems == [
        "The step id 'step_1' is used by 2 steps; every step needs its own id.",
        "Step 'step_1' can never start: it is in a dependency cycle, or waits for a step that is.",
        "Step 'step_2' can never start: it is in a dependency cycle, or waits for a step that is.",
    ]


def test_a_step_with_an_empty_id_is_reported_by_its_place_in_the_plan() -> None:
    problems = problems_of(step("step_1"), step(""))

    assert problems == ["Step number 2 of the plan has an empty id."]


def test_a_step_with_an_empty_input_is_reported() -> None:
    step_with_no_instruction = step("step_1").model_copy(update={"input": "  "})

    assert problems_of(step_with_no_instruction) == ["Step 'step_1' has an empty input."]


def test_a_dependency_listed_twice_is_reported() -> None:
    problems = problems_of(step("step_1"), step("step_2", dependencies=("step_1", "step_1")))

    assert problems == ["Step 'step_2' lists the dependency 'step_1' more than once."]
