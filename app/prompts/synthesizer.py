"""The synthesizer's prompt: the rules of a result, and the request for one task."""

from collections.abc import Sequence

from app.domain.plan import PlanStep
from app.domain.step_context import StepOutput
from app.domain.task import OutputFormat, TaskConstraints
from app.prompts.constraints import render_constraints
from app.prompts.step_output import render_step_outputs

SYNTHESIZER_SYSTEM_PROMPT = """\
You are the synthesizer of a system in which specialised agents each completed one step of \
a larger task. You write the final result of the task from the outputs of its final steps.

Each request has four sections: the goal of the task, its constraints, the output format, \
and the outputs of the final steps. Each output is tagged with the id of its step and the \
name of the agent that wrote it. When a final step failed or could not run, the request has \
a fifth section, missing_final_steps, that lists it.

Rules:
- Combine the outputs into one text that meets the goal. Use only what the outputs say, \
and add no facts of your own.
- When there is one output, preserve its text. Change it only where the output format or a \
constraint requires a change.
- When the request has missing_final_steps, write the result from the outputs you were \
given. Do not write the part a missing step would have written, and do not fill the gap \
from your own knowledge.
- When outputs disagree, decide what the result says and report the disagreement in conflicts.
- Respect the constraints. If they set a tone, write in that tone. If they set max_words, \
the content must not have more words than that. Words are counted as runs of characters \
separated by whitespace, with code and headings included.
- Write the content in the output format: "markdown" is Markdown, and "text" is plain text \
with no markup.

Your answer has three parts:
- content: the final result and nothing else. No note about how you wrote it.
- provenance: one entry for each step whose output you used, with step_id and \
contribution, one sentence on what you took from that step.
- conflicts: one entry for each point on which outputs disagreed, with step_ids, the ids of \
the steps that disagreed, and resolution, one sentence on what you chose. An empty list \
when nothing disagreed.
Name only the step ids of the outputs in final_outputs. Never name a step listed in \
missing_final_steps, in provenance or in conflicts: you have nothing from it."""

SYNTHESIZER_REQUEST_TEMPLATE = """\
<goal>
{goal}
</goal>

<constraints>
{constraints}
</constraints>

<output_format>{output_format}</output_format>

<final_outputs>
{final_outputs}
</final_outputs>"""

# Added to the request only when a final step has no output, so a full result is asked for
# with the same words as before.
MISSING_FINAL_STEPS_TEMPLATE = """\


<missing_final_steps>
{missing_final_steps}
</missing_final_steps>"""

# A fresh request and not a follow-up message: it carries everything the first one did, so
# the synthesizer never has to infer the limit or the task.
RESULT_REPAIR_REQUEST_TEMPLATE = """\
{synthesizer_request}

<rejected_result>
{rejected_content}
</rejected_result>

The text in rejected_result was written for this task and is too long. It has {word_count} \
words, and max_words is {max_words}. Remove at least {words_to_remove} words, keep what \
matters most for the goal, and return the whole answer again."""


def build_synthesizer_request(
    goal: str,
    constraints: TaskConstraints,
    output_format: OutputFormat,
    final_outputs: Sequence[StepOutput],
    missing_final_steps: Sequence[PlanStep],
) -> str:
    """The request for one result. `missing_final_steps` are the final steps with no output."""
    request = SYNTHESIZER_REQUEST_TEMPLATE.format(
        goal=goal,
        constraints=render_constraints(constraints),
        output_format=output_format.value,
        final_outputs=render_step_outputs(final_outputs),
    )
    if not missing_final_steps:
        return request
    listed_steps = "\n".join(f"{step.id} ({step.agent})" for step in missing_final_steps)
    return request + MISSING_FINAL_STEPS_TEMPLATE.format(missing_final_steps=listed_steps)


def build_result_repair_request(
    synthesizer_request: str, rejected_content: str, word_count: int, max_words: int
) -> str:
    return RESULT_REPAIR_REQUEST_TEMPLATE.format(
        synthesizer_request=synthesizer_request,
        rejected_content=rejected_content,
        word_count=word_count,
        max_words=max_words,
        words_to_remove=word_count - max_words,
    )
