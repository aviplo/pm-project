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


# The example plan of the assignment.
BLOG_POST_PLAN = [
    step("step_1"),
    step("step_2"),
    step("step_3", agent="analysis", dependencies=("step_1", "step_2")),
    step("step_4", agent="code"),
    step("step_5", agent="writing", dependencies=("step_3", "step_4")),
]
