"""How the output of a completed step is written into a prompt, the same for every reader."""

import json
from collections.abc import Sequence

from app.domain.step_context import StepOutput

STEP_OUTPUT_TEMPLATE = """\
<output step_id="{step_id}" agent="{agent}"{summary_mark}>
<content>
{content}
</content>
<sources>{sources}</sources>
</output>"""
# Tells the reader that it holds a shortened text, not the words the step wrote.
SUMMARY_MARK = 'summary="true"'


def render_step_outputs(outputs: Sequence[StepOutput]) -> str:
    return "\n\n".join(_render_step_output(output) for output in outputs)


def _render_step_output(output: StepOutput) -> str:
    return STEP_OUTPUT_TEMPLATE.format(
        step_id=output.step_id,
        agent=output.agent,
        summary_mark=f" {SUMMARY_MARK}" if output.is_a_summary else "",
        content=output.content,
        # Text in any language is kept as written, not escaped.
        sources=json.dumps(list(output.sources), ensure_ascii=False, separators=(",", ":")),
    )
