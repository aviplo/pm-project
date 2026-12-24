"""The rules a plan must meet before any agent runs."""

from collections import Counter
from collections.abc import Mapping, Sequence

from app.domain.plan import PlanStep
from app.domain.scheduling import compute_parallel_groups


def find_plan_problems(
    steps: Sequence[PlanStep],
    actions_by_agent: Mapping[str, Sequence[str]],
    max_steps: int,
) -> list[str]:
    """Returns everything wrong with the plan, one sentence per problem; empty when valid."""
    if not steps:
        return ["The plan has no steps."]
    return [
        *_step_count_problems(steps, max_steps),
        *_empty_id_problems(steps),
        *_repeated_id_problems(steps),
        *_agent_problems(steps, actions_by_agent),
        *_action_problems(steps, actions_by_agent),
        *_empty_input_problems(steps),
        *_repeated_dependency_problems(steps),
        *_missing_dependency_problems(steps),
        *_self_dependency_problems(steps),
        *_cycle_problems(steps),
    ]


def _step_count_problems(steps: Sequence[PlanStep], max_steps: int) -> list[str]:
    if len(steps) <= max_steps:
        return []
    return [f"The plan has {len(steps)} steps, and the limit is {max_steps}."]


def _empty_id_problems(steps: Sequence[PlanStep]) -> list[str]:
    # Such a step has no id to be named by, so the sentence names its place in the plan.
    return [
        f"Step number {number} of the plan has an empty id."
        for number, step in enumerate(steps, start=1)
        if not step.id.strip()
    ]


def _repeated_id_problems(steps: Sequence[PlanStep]) -> list[str]:
    uses_by_id = Counter(step.id for step in steps)
    return [
        f"The step id '{step_id}' is used by {uses} steps; every step needs its own id."
        for step_id, uses in uses_by_id.items()
        if uses > 1
    ]


def _agent_problems(
    steps: Sequence[PlanStep], actions_by_agent: Mapping[str, Sequence[str]]
) -> list[str]:
    existing_agents = ", ".join(actions_by_agent)
    return [
        f"Step '{step.id}' names the agent '{step.agent}', which does not exist. "
        f"The agents are: {existing_agents}."
        for step in steps
        if step.agent not in actions_by_agent
    ]


def _action_problems(
    steps: Sequence[PlanStep], actions_by_agent: Mapping[str, Sequence[str]]
) -> list[str]:
    problems = []
    for step in steps:
        offered_actions = actions_by_agent.get(step.agent)
        # An agent that does not exist is reported by the agent rule, once.
        if offered_actions is None or step.action in offered_actions:
            continue
        problems.append(
            f"Step '{step.id}' asks the agent '{step.agent}' for the action '{step.action}', "
            f"which it does not offer. Its actions are: {', '.join(offered_actions)}."
        )
    return problems


def _empty_input_problems(steps: Sequence[PlanStep]) -> list[str]:
    return [f"Step '{step.id}' has an empty input." for step in steps if not step.input.strip()]


def _repeated_dependency_problems(steps: Sequence[PlanStep]) -> list[str]:
    return [
        f"Step '{step.id}' lists the dependency '{dependency}' more than once."
        for step in steps
        for dependency, uses in Counter(step.dependencies).items()
        if uses > 1
    ]


def _missing_dependency_problems(steps: Sequence[PlanStep]) -> list[str]:
    ids_in_plan = {step.id for step in steps}
    return [
        f"Step '{step.id}' depends on '{dependency}', which is not a step in the plan."
        for step in steps
        for dependency in step.dependencies
        if dependency not in ids_in_plan
    ]


def _self_dependency_problems(steps: Sequence[PlanStep]) -> list[str]:
    return [
        f"Step '{step.id}' depends on itself." for step in steps if step.id in step.dependencies
    ]


def _cycle_problems(steps: Sequence[PlanStep]) -> list[str]:
    startable_ids = {
        step_id
        for group in compute_parallel_groups(_without_dependencies_reported_already(steps))
        for step_id in group
    }
    # Each id once, in the plan's order, even when two steps wrongly share it.
    ids_that_never_start = dict.fromkeys(step.id for step in steps if step.id not in startable_ids)
    return [
        f"Step '{step_id}' can never start: it is in a dependency cycle, "
        "or waits for a step that is."
        for step_id in ids_that_never_start
    ]


def _without_dependencies_reported_already(steps: Sequence[PlanStep]) -> list[PlanStep]:
    # A dependency that is not in the plan, and a step's dependency on itself, each have
    # their own rule. Left in, they would also make the step look like part of a cycle.
    ids_in_plan = {step.id for step in steps}
    return [
        step.model_copy(
            update={
                "dependencies": [
                    dependency
                    for dependency in step.dependencies
                    if dependency in ids_in_plan and dependency != step.id
                ]
            }
        )
        for step in steps
    ]
