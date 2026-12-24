"""The user message an agent receives for one step.

Each part of the request sits in its own tagged section, so the model can tell the
instruction apart from the material around it.
"""

from app.domain.task import TaskConstraints
from app.prompts.constraints import render_constraints

# Every agent's system prompt carries this sentence, so it changes together with the template.
STEP_REQUEST_DESCRIPTION = (
    "Each request has three sections: the action, the instruction and the constraints of the task."
)
STEP_REQUEST_TEMPLATE = """\
<action>{action}</action>

<instruction>
{instruction}
</instruction>

<constraints>
{constraints}
</constraints>"""


def build_step_request(action: str, instruction: str, constraints: TaskConstraints) -> str:
    return STEP_REQUEST_TEMPLATE.format(
        action=action,
        instruction=instruction,
        constraints=render_constraints(constraints),
    )
