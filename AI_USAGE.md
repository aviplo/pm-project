# AI Tool Usage

## Tools I Used

- Claude Code, in the VS Code extension and on the command line
  (CLI): design review before coding, project setup, and implementation under review.
- Skills, most of them from [Matt Pocock](https://github.com/mattpocock/skills), some
  rewritten to fit the way I work:
  - `/grill`: question the design before any code
  - `/spec` with `/tickets`: write the spec and split it into tickets
  - `/tdd`: write the test first
  - `/code-review` with `/simplify`: check the work and clean up the code
  - `/commit-by-feature`: one commit per feature

My changes:

1. **`/build`:** I added a plain-language report for each ticket, three levels of tests, and
   a model for each kind of work:
   - Fable: plans and assigns the work, writes no code
   - Opus: hard tickets, debugging and code review
   - Sonnet: tickets across several files, merging, and browser and UX checks
   - Haiku: small tickets, exploring the code and running tests
2. **Tickets are a tree:** epic, task, subtask. Building starts from the lowest tickets.
3. **`/commit-by-feature`:** I wrote it myself because I saw the need for it.

## What Helped Most

### 1. The design questions before any code

Before writing code I had the agent question the design in rounds, each question with its
own recommended answer. The questions helped more than the answers: they showed which
decisions were still open, and let me struggle with the solution myself.

### 2. A separate review after every ticket

After every ticket I opened a new session to review the code. The new session did not
see how the code was written, so it checked the work from scratch.

One example: the agent told me that cancelling a task was done, and all 273 tests passed.
The review still found a bug. I cancel a task and get `cancelled` back,
but the work in the background does not know. It writes `planning` over the status and
runs the whole plan, and I pay for all the LLM calls.

The fix: the status is now changed in one database update that checks the current status
first. If the task is already finished or cancelled, nothing is written. I added a test
for this case.

## What I Had to Fix

### 1. Crash recovery: the AI said I needed a Redis queue

**What the AI said:** If the server crashes during an LLM call, only a durable queue such as
Redis can recover the task. With a database it stays stuck.

**Why it was wrong:** The database already holds every task, its steps and their outputs. On a
single server, a function that runs at startup can find the unfinished tasks there.

**What I decided:** No Redis. At startup, every unfinished task is marked `failed` and its
completed outputs are kept. Resuming the task from them is possible but not built. The AI was
right about one case: more than one server does need a queue for parallel work.

### 2. Parallel execution: the AI's wording would have made step 3 wait for step 4

**What the AI wrote:** The design notes described the steps as running in groups: [1, 2, 4],
then [3], then [5]. Read literally, step 3 waits for step 4, although it needs only 1 and 2.

**How I found it:** I walked through the assignment's example by hand.

**What I decided:** A step starts as soon as its own dependencies complete. The groups are for
display only, and a test checks that step 3 starts while step 4 is still running.

Two smaller cases:

- Agent context: the AI listed three things in an agent's prompt (the instruction, the
  outputs of its dependencies, the constraints) and left out the system prompt, which is
  what makes one agent different from another.
- Failure handling: the AI said to "stop" the steps that depend on a failed step. A
  dependent step has not started, so there is nothing to stop; it is never started and is
  marked `skipped`.

## What AI Struggled With

### Its confidence did not tell me whether it was right

The AI sounds just as sure when it is wrong as when it is right.

One example: the first design draft had a rule that rejected any step whose output no
other step uses. The same draft also said that a step with no steps depending on it sends
its output to the synthesizer. These two things do not fit together, but both were written
as if they were decided.

I checked it with a simple plan. The task asks for a post and a code example. The code
step has no step that depends on it, but its output is still needed in the result. So the
rule was wrong and I removed it. A step that no other step depends on is a final step, and
the synthesizer gets the outputs of all final steps. Later I used the same definition to
decide when a task fails: only when no final step completed.

What I learned: I do not accept a recommendation because it sounds sure. I test it on a
simple example first.

### Two sessions working on the same files

During the review of one ticket, a second agent session began building the next ticket on
top of the first one's uncommitted changes, in the same working tree. The second
agent did not check for uncommitted changes and did not warn me. The review's findings
then pointed at files that held two tickets' work, and the first ticket could not be
committed as it stood. I stopped the second session. The two sets of changes had to be
separated by hand, file by file and in places change by change, and the checks were run again
on the first ticket's state alone before it was committed.

What I took from it: one session works on the repository at a time, and a ticket is
committed before the next one starts.
