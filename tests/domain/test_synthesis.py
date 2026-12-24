"""Synthesis: which steps are final, what a step is built on, and the check of the step ids."""

from app.domain.plan import PlanStep
from app.domain.synthesis import (
    Conflict,
    ProvenanceClaim,
    SynthesizerAnswer,
    final_steps,
    step_ids_the_synthesizer_was_not_given,
    steps_a_step_is_built_on,
)
from tests.domain.plan_steps import BLOG_POST_PLAN, step


def ids_of(steps: list[PlanStep]) -> list[str]:
    return [plan_step.id for plan_step in steps]


def test_the_final_steps_are_the_steps_no_other_step_depends_on() -> None:
    plan = [step("step_1"), step("step_2", dependencies=("step_1",)), step("step_3")]

    assert ids_of(final_steps(plan)) == ["step_2", "step_3"]


def test_the_example_plan_has_one_final_step() -> None:
    assert ids_of(final_steps(BLOG_POST_PLAN)) == ["step_5"]


def test_a_step_is_built_on_every_step_it_depends_on_directly_or_through_other_steps() -> None:
    assert ids_of(steps_a_step_is_built_on("step_5", BLOG_POST_PLAN)) == [
        "step_1",
        "step_2",
        "step_3",
        "step_4",
    ]
    assert ids_of(steps_a_step_is_built_on("step_3", BLOG_POST_PLAN)) == ["step_1", "step_2"]


def test_a_step_with_no_dependencies_is_built_on_nothing() -> None:
    assert steps_a_step_is_built_on("step_4", BLOG_POST_PLAN) == []


def test_a_step_reached_by_two_paths_is_listed_once() -> None:
    diamond_plan = [
        step("step_1"),
        step("step_2", dependencies=("step_1",)),
        step("step_3", dependencies=("step_1",)),
        step("step_4", dependencies=("step_2", "step_3")),
    ]

    assert ids_of(steps_a_step_is_built_on("step_4", diamond_plan)) == [
        "step_1",
        "step_2",
        "step_3",
    ]


def answer_naming(
    provenance_step_ids: list[str], conflict_step_ids: list[str]
) -> SynthesizerAnswer:
    return SynthesizerAnswer(
        content="The final text.",
        provenance=[
            ProvenanceClaim(step_id=step_id, contribution="The main argument.")
            for step_id in provenance_step_ids
        ],
        conflicts=[Conflict(step_ids=conflict_step_ids, resolution="Took the newer figure.")],
    )


def test_an_answer_that_names_only_the_steps_it_was_given_passes_the_check() -> None:
    answer = answer_naming(["step_3", "step_4"], ["step_3", "step_4"])

    assert step_ids_the_synthesizer_was_not_given(answer, ["step_3", "step_4"]) == []


def test_a_step_named_in_the_provenance_that_was_not_given_is_found() -> None:
    answer = answer_naming(["step_3", "step_1"], ["step_3", "step_4"])

    assert step_ids_the_synthesizer_was_not_given(answer, ["step_3", "step_4"]) == ["step_1"]


def test_a_step_named_in_a_conflict_that_was_not_given_is_found_once() -> None:
    answer = answer_naming(["step_9"], ["step_9", "step_2"])

    assert step_ids_the_synthesizer_was_not_given(answer, ["step_3"]) == ["step_9", "step_2"]
