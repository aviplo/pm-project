"""Builds plan steps for the domain tests."""

from app.domain.plan import PlanStep


def step(
    step_id: str,
    agent: str = "research",
    action: str = "search",
    dependencies: tuple[str, ...] = (),
) -> PlanStep:
    return PlanStep(
        id=step_id,
        agent=agent,
        action=action,
        input=f"Do the work of {step_id}",
        dependencies=list(dependencies),
    )
