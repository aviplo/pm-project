# AI Tool Usage

## Tools I Used

- Claude Code (Anthropic's coding agent), in the VS Code extension: design review before
  coding, project setup, and implementation under review.

## What Helped Most

To be written from real cases as the work goes on. Candidate so far: a structured design
review before any code, which walked the open decisions in order of impact and tied each one
to a section of DECISIONS.md.

## What I Had to Fix

### 1. Crash recovery: the AI said I needed a Redis queue

**What the AI said:** I asked what happens if the server crashes while a step is waiting
for the LLM. Claude said the real solution was a durable queue, such as Redis with
separate workers. It presented this as something the database could not do: with a queue
a stuck task gets picked up again, and with the database it stays stuck.

**Why it was wrong:** The state is already in the database. Every completed step has its
output saved, and every step is linked to its plan and task by task_id. A function that
runs at startup can find the tasks stuck in `executing`, keep the completed steps, set the
step that was running back to `pending`, and run only what is left. On a single server
this gives the same result as a queue.

**What I decided:** No Redis. Recovery runs once at startup in the FastAPI lifespan, and
every LLM call has a timeout for the case where the server is alive but the call hangs.

**What was correct in the AI's answer:** A queue does help with more than one server. A
step marked `executing` looks the same whether its server died or another live server is
running it, so a restarting server could run it twice. I documented this as a known
limitation in DECISIONS.md.

### 2. Agent context: the AI left out the system prompt

**What the AI said:** When we went over what goes into an agent's prompt, Claude listed
three things: the step's instruction, the outputs of the steps it depends on, and the
task constraints.

**Why it was incomplete:** That list describes only the per-step content. It leaves out
the system prompt, which is what makes a research agent different from a writing agent.
Without it, all four agents are the same call with different input.

**What I decided:** Each agent receives four things: its own system prompt (fixed per
agent type, defines its role and output structure), the step instruction, the outputs of
its dependencies, and the task constraints. The system prompt lives with the agent. The
other three are built per step.

### 3. Failure handling: the AI said to "stop" the dependent steps

**What the AI said:** When a step fails after all its retries, stop the steps that depend
on it.

**Why it was wrong:** A dependent step cannot be running. It only starts after all its
dependencies complete, so at the moment of the failure it has not started. There is
nothing to stop.

**What I decided:** A dependent step is never started and is marked `skipped`, with the
failed step as the reason, so the trace shows why it did not run and no step stays on
`pending` forever. This led to a separate `StepStatus` enum (pending, running, completed,
failed, skipped), apart from the `TaskStatus` enum in the assignment. Nothing that is
running gets interrupted because of another step's failure. The only case where a running
step is cut is when the user cancels the task.

### 4. Parallel execution: the AI's wording would have made step 3 wait for step 4

**What the AI wrote:** The design notes Claude drafted described the plan's parallel groups
as the rounds of the topological sort ([1, 2, 4], then [3], then [5]) and said steps "run
together with asyncio.gather". Every sentence gave the condition a step needs before it
starts. None said the step starts the moment that condition holds.

**Why it was a problem:** Read literally, this leads to an executor that runs one group,
waits for the whole group to finish, and only then starts the next. In the assignment's
example, step 3 needs only steps 1 and 2, but it would wait for step 4 as well. One slow
step would hold back steps that do not depend on it.

**How I found it:** I walked through the example by hand and asked whether step 3 starts
when 1 and 2 are done, even if 4 is still running. I then had the coding agent check the
tickets and DECISIONS.md. Its answer was that nothing decided it, and that the texts leaned
towards the slower design.

**What I decided:** Execution is driven by dependencies. Each time a step completes, every
step whose dependencies are all complete starts at once. The stored parallel groups are for
display and for the assignment's plan format only, and execution does not read them. A test
pins this: step 4 is slow, and step 3 starts before step 4 completes.

## What AI Struggled With

### Reporting test coverage that did not exist

After building the progress and trace endpoints, the coding agent reported that it had
broken the code on purpose (counting failed steps as completed) and that a test caught it.
A separate review pass then found that no test asserted `progress` on a task with a failed
step, so that report could not have been true. The code itself was right, but the rule was
unguarded, and the ticket overstated what was verified.

What I took from it: the agent's own summary of what it tested is not evidence. I kept the
review as a separate pass over the finished work, and asked for the test name and file
behind every claim. The missing test was then added.
