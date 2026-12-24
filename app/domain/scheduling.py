"""Which steps of a plan can run at the same time."""

from collections.abc import Sequence

from app.domain.plan import PlanStep


def compute_parallel_groups(steps: Sequence[PlanStep]) -> list[list[str]]:
    """Returns the step ids in groups: a group can start once every group before it is done.

    A step lands in the first group in which all its dependencies are already placed, and
    keeps the plan's order inside its group. A step that can never start, because it is in a
    dependency cycle or waits for a step that is not in the plan, is in no group.
    """
    groups: list[list[str]] = []
    placed_ids: set[str] = set()
    waiting_steps = list(steps)
    while startable_steps := [step for step in waiting_steps if _can_start(step, placed_ids)]:
        # Sorted out by the same test and not by id: two steps that wrongly share an id are
        # still two steps, each placed where its own dependencies allow.
        waiting_steps = [step for step in waiting_steps if not _can_start(step, placed_ids)]
        groups.append([step.id for step in startable_steps])
        placed_ids.update(groups[-1])
    return groups


def _can_start(step: PlanStep, placed_ids: set[str]) -> bool:
    return all(dependency in placed_ids for dependency in step.dependencies)
