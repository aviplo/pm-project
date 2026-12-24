"""Synthesis: which outputs become the result, and what the synthesizer answers."""

from collections.abc import Collection, Sequence
from typing import Annotated

from pydantic import BaseModel, Field, field_validator

from app.domain.plan import PlanStep


class ProvenanceClaim(BaseModel):
    """The synthesizer's own report of what it took from one step. Not a verified fact."""

    step_id: str
    contribution: Annotated[str, Field(min_length=1)]


class StepReference(BaseModel):
    step_id: str
    agent: str


class ProvenanceEntry(ProvenanceClaim):
    """A claim of the synthesizer, with the facts the plan adds to it."""

    agent: str
    # The steps that step depends on, directly or through other steps: the chain behind it.
    built_on: list[StepReference]


class Conflict(BaseModel):
    """A point on which outputs disagreed, and what the synthesizer chose."""

    step_ids: list[str]
    resolution: Annotated[str, Field(min_length=1)]


class SynthesizerAnswer(BaseModel):
    content: Annotated[str, Field(min_length=1)]
    provenance: list[ProvenanceClaim]
    conflicts: list[Conflict]

    @field_validator("content")
    @classmethod
    def content_has_words(cls, content: str) -> str:
        # A validator and not a pattern on the field: a pattern would go into the schema
        # the model is given, and this rule is for the code to check.
        if not content.strip():
            raise ValueError("The content has no words")
        return content


def final_steps(steps: Sequence[PlanStep]) -> list[PlanStep]:
    """The steps no other step depends on, in the plan's order. Their outputs become the result."""
    ids_depended_on = {dependency for step in steps for dependency in step.dependencies}
    return [step for step in steps if step.id not in ids_depended_on]


def steps_a_step_is_built_on(step_id: str, steps: Sequence[PlanStep]) -> list[PlanStep]:
    """The steps it depends on, directly or through other steps, in the plan's order."""
    dependencies_by_id = {step.id: step.dependencies for step in steps}
    ids_built_on: set[str] = set()
    ids_to_follow = list(dependencies_by_id[step_id])
    while ids_to_follow:
        followed_id = ids_to_follow.pop()
        if followed_id in ids_built_on:
            continue
        ids_built_on.add(followed_id)
        ids_to_follow.extend(dependencies_by_id[followed_id])
    return [step for step in steps if step.id in ids_built_on]


def step_ids_the_synthesizer_was_not_given(
    answer: SynthesizerAnswer, given_step_ids: Collection[str]
) -> list[str]:
    """The step ids the answer names without having received their output, each once.

    A model that names a step it never saw is inventing where its text came from.
    """
    named_step_ids = [claim.step_id for claim in answer.provenance]
    for conflict in answer.conflicts:
        named_step_ids.extend(conflict.step_ids)
    not_given = [step_id for step_id in named_step_ids if step_id not in given_step_ids]
    return list(dict.fromkeys(not_given))


def provenance_with_the_facts_of_the_plan(
    claims: Sequence[ProvenanceClaim], steps: Sequence[PlanStep]
) -> list[ProvenanceEntry]:
    """Adds to each claim the agent of its step and the steps that step is built on."""
    agent_by_step_id = {step.id: step.agent for step in steps}
    return [
        ProvenanceEntry(
            step_id=claim.step_id,
            contribution=claim.contribution,
            agent=agent_by_step_id[claim.step_id],
            built_on=[
                StepReference(step_id=step.id, agent=step.agent)
                for step in steps_a_step_is_built_on(claim.step_id, steps)
            ],
        )
        for claim in claims
    ]
