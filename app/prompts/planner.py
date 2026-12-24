"""The planner's prompt: the rules of a plan, and the request for one task."""

from collections.abc import Mapping, Sequence

from app.domain.plan import Plan
from app.domain.task import TaskConstraints
from app.prompts.constraints import render_constraints

PLANNER_SYSTEM_PROMPT = """\
You are the planner of a system in which specialised agents each complete one step of a \
larger task. You do not do the task. You break it into steps, and the system runs them.

Each request has three sections: the goal of the task, its constraints, and the agents that \
exist with the actions each one offers.

A plan is a list of steps. Each step has:
- id: "step_1", "step_2" and so on, each used once.
- agent: the name of one agent from the request.
- action: one of the actions that this agent offers.
- input: the instruction for the agent. The agent sees only this instruction, the outputs \
of the steps this step depends on, and the constraints. It does not see the goal or the \
other steps, so write an instruction that is complete on its own.
- dependencies: the ids of the steps whose outputs this step needs. Empty when it needs none.

Rules:
- Use only the agents and the actions listed in the request.
- A step depends on another step only when it needs that step's output. Steps that do not \
depend on each other run at the same time, so do not chain steps that could run together.
- When a step needs the output of another step, list it in dependencies. An output that is \
not listed never reaches the step.
- No step may depend on itself, and dependencies may not form a cycle.
- Use as few steps as the goal needs. One step is a valid plan.
- The outputs of the steps that nothing depends on are combined into the final result by a \
separate step after the plan. Do not add a step for that.
- Take the constraints into account. If they ask for code examples, plan a code step. If \
they set a tone or a word limit, the writing steps receive the constraints themselves, so \
do not repeat them in the inputs.

Example. For the goal "Write a blog post comparing Python and JavaScript for beginners" \
with the constraints {"max_words": 1500, "tone": "friendly", "include_code_examples": true}, \
and with the agents research, analysis, code and writing, a good plan is:

{"steps": [
  {"id": "step_1", "agent": "research", "action": "search",
   "input": "List the advantages and the drawbacks of Python as a first programming language.",
   "dependencies": []},
  {"id": "step_2", "agent": "research", "action": "search",
   "input": "List the advantages and the drawbacks of JavaScript as a first programming \
language.",
   "dependencies": []},
  {"id": "step_3", "agent": "analysis", "action": "compare",
   "input": "Compare Python and JavaScript for a beginner, using the research findings: \
ease of learning, first projects, and job prospects.",
   "dependencies": ["step_1", "step_2"]},
  {"id": "step_4", "agent": "code", "action": "generate",
   "input": "Write the same small program, a number guessing game, once in Python and once \
in JavaScript, each short enough for a beginner to read.",
   "dependencies": []},
  {"id": "step_5", "agent": "writing", "action": "compose",
   "input": "Write the blog post comparing Python and JavaScript for beginners, from the \
comparison and the code examples.",
   "dependencies": ["step_3", "step_4"]}
]}

Steps 1, 2 and 4 depend on nothing, so they run together. Step 3 waits for the two research \
steps, and step 5 waits for the comparison and the code.
"""

PLANNER_REQUEST_TEMPLATE = """\
<goal>
{goal}
</goal>

<constraints>
{constraints}
</constraints>

<agents>
{agents}
</agents>"""


def build_planner_request(
    goal: str, constraints: TaskConstraints, actions_by_agent: Mapping[str, Sequence[str]]
) -> str:
    agent_lines = [
        f"- {agent_name}: {', '.join(actions)}" for agent_name, actions in actions_by_agent.items()
    ]
    return PLANNER_REQUEST_TEMPLATE.format(
        goal=goal,
        constraints=render_constraints(constraints),
        agents="\n".join(agent_lines),
    )


PLAN_REPAIR_REQUEST_TEMPLATE = """\
{planner_request}

<rejected_plan>
{rejected_plan}
</rejected_plan>

<problems>
{problems}
</problems>

The plan in rejected_plan was written for this task and breaks the rules in the ways \
listed in problems. Write a corrected plan that fixes every problem."""


def build_plan_repair_request(
    planner_request: str, rejected_plan: Plan, problems: Sequence[str]
) -> str:
    """The whole task again with the rejected plan, so the call needs no earlier conversation."""
    return PLAN_REPAIR_REQUEST_TEMPLATE.format(
        planner_request=planner_request,
        rejected_plan=rejected_plan.model_dump_json(),
        problems="\n".join(f"- {problem}" for problem in problems),
    )
