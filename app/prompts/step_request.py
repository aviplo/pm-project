"""The user message an agent receives for one step.

Each part of the request sits in its own tagged section, so the model can tell the
instruction apart from the material around it.
"""

import json
from collections.abc import Sequence

from app.domain.step_context import StepOutput
from app.domain.task import TaskConstraints
from app.prompts.constraints import render_constraints

# Every agent's system prompt carries this sentence, so it changes together with the template.
STEP_REQUEST_DESCRIPTION = (
    "Each request has four sections: the action, the instruction, the constraints of the "
    "task, and the outputs of the steps this step depends on."
)
STEP_REQUEST_TEMPLATE = """\
<action>{action}</action>

<instruction>
{instruction}
</instruction>

<constraints>
{constraints}
</constraints>

<dependency_outputs>
{dependency_outputs}
</dependency_outputs>"""
DEPENDENCY_OUTPUT_TEMPLATE = """\
<output step_id="{step_id}" agent="{agent}">
<content>
{content}
</content>
<sources>{sources}</sources>
</output>"""
# The section is always there, so the description above is true for every step.
NO_DEPENDENCY_OUTPUTS = "This step depends on no earlier step, so there are no outputs here."


def build_step_request(
    action: str,
    instruction: str,
    constraints: TaskConstraints,
    dependency_outputs: Sequence[StepOutput],
) -> str:
    return STEP_REQUEST_TEMPLATE.format(
        action=action,
        instruction=instruction,
        constraints=render_constraints(constraints),
        dependency_outputs=_render_dependency_outputs(dependency_outputs),
    )


def _render_dependency_outputs(dependency_outputs: Sequence[StepOutput]) -> str:
    if not dependency_outputs:
        return NO_DEPENDENCY_OUTPUTS
    return "\n\n".join(_render_dependency_output(output) for output in dependency_outputs)


def _render_dependency_output(output: StepOutput) -> str:
    return DEPENDENCY_OUTPUT_TEMPLATE.format(
        step_id=output.step_id,
        agent=output.agent,
        content=output.content,
        # Text in any language is kept as written, not escaped.
        sources=json.dumps(list(output.sources), ensure_ascii=False, separators=(",", ":")),
    )
