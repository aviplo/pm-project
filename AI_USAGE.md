# AI Tool Usage

## Tools I Used

- Claude Code, in the VS Code extension and on the command line
  (CLI): design review before coding, project setup, and implementation under review.
- Skills, most of them from [Matt Pocock](https://github.com/mattpocock/skills), some
  rewritten to fit the way I work:
  - `/grill`: question the design before any code
  - `/spec` with `/tickets`: write the spec and split it into tickets
  - `/tdd`: build test first
  - `/code-review` with `/simplify`: check the work and clean up the code
  - `/commit-by-feature`: one commit per feature

My changes:

1. **`/build`:** I added a plain-language report for each ticket, three levels of tests, and
   a model for each kind of work:
   - Fable: plans and assigns the work, writes no code
   - Opus: hard tickets, debugging and code review
   - Sonnet: tickets across several files, merging, and browser and UX checks
   - Haiku: small tickets, exploring the code and running tests
2. **Tickets are a tree:** epic, task, subtask. Only the lowest tickets are built.
3. **ClickUp:** a skill that works on my open ClickUp tickets in parallel. I use it in my
   daily work, not in this project.
4. **`/commit-by-feature`:** I wrote it myself because I saw the need for it.

## What Helped Most

### 1. The design questions before any code

Before writing code I had the agent question the design in rounds, each question with its
own recommended answer. The questions helped more than the answers: they showed which
decisions were still open, such as whether a failed step fails the task or only the steps
built on it. Two decisions were my own additions: the word limit is checked on the
synthesizer's output, and the result reports input and output tokens separately.

### 2. A separate review after every ticket

After each ticket I ran a cleanup pass and a review in fresh sessions that had not seen the
code being written. They found real bugs in work reported as done. For example, a cancel
could answer `cancelled` and the background work then wrote `planning` over it. The lesson:
the session that wrote the code is the wrong one to judge it.

### 3. A measurement that showed where the synthesizer's tokens went

The first real run of the assignment's example took 229 seconds, and the synthesizer's
call alone took 95.8 seconds and 13,539 output tokens, close to both limits of that time
(120 seconds and 16,000 tokens). I asked the agent to find out why before changing
anything. It counted the tokens of the answer text itself, about 3,800, which showed that
about 72% of the output tokens were reasoning and not the answer. The cause was upstream:
the writing step had delivered 1,568 words against a limit of 1,500, so the synthesizer
spent its effort trimming 110 words. That changed what I fixed: the limits were raised to
300 seconds and 21,000 tokens, and the writing agent's prompt now aims about 10% under the
word limit. The effect of the prompt change is not measured yet.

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

### 2. Parallel execution: the AI's wording would have made step 3 wait for step 4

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

Two smaller cases:

- Agent context: the AI listed three things in an agent's prompt (the instruction, the
  outputs of its dependencies, the constraints) and left out the system prompt, which is
  what makes one agent different from another.
- Failure handling: the AI said to "stop" the steps that depend on a failed step. A
  dependent step has not started, so there is nothing to stop; it is never started and is
  marked `skipped`.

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

### Two sessions working on the same files

During the review of one ticket, a second agent session began building the next ticket on
top of the first one's uncommitted changes, in the same working tree. The review's findings
then pointed at files that held two tickets' work, and the first ticket could not be
committed as it stood. I stopped the second session. The two sets of changes had to be
separated by hand, file by file and in places hunk by hunk, and the checks were run again
on the first ticket's state alone before it was committed.

What I took from it: one session works on the repository at a time, and a ticket is
committed before the next one starts.
