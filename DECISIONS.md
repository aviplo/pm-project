# Design Decisions

## 1. Task Decomposition Strategy

**Approach chosen:** One LLM call to a planner returns the whole plan before any agent runs. The code validates the plan and then executes it; the plan does not change during the run.

**Planner prompt:** A short set of rules and one complete example plan, then the task's goal, its constraints and the agents that exist, each in a tagged section. The answer is a fixed structure, not free text.

**Validation:** Two layers, before any agent runs: Pydantic checks the shape of the answer (fields and types), and our own code then checks the rules. Every broken rule is reported, and the planner gets two repairs; a plan that is still invalid fails the task.

### How does the planner break down a task?

The planner returns a list of steps. Each step has an id, an agent, an action, an input (the instruction for the agent) and its dependencies. Three rules in the prompt shape the breakdown:
- **As few steps as the goal needs.** One step is a valid plan.
- **Each input is complete on its own.** An agent sees its instruction, the outputs of the steps it depends on and the constraints. It does not see the goal or the other steps.
- **No step for combining the results.** The synthesizer always does that after the plan.

### What context does it need?

- **The goal,** as the client wrote it.
- **The constraints,** because they can change the plan: `include_code_examples` calls for a code step. This is guidance only; validation does not check that the plan follows them.
- **The agents and the actions of each,** read from the registry, so the prompt lists what really exists.

### How does it identify dependencies?

The planner, an LLM, decides the dependencies.
The prompt gives it one test: a step depends on another only when it needs that step's
output. It also explains both sides of the rule:
- A missing dependency loses data, because a step receives only the outputs of the steps
  it lists.
- An unneeded dependency loses time, because steps that do not depend on each other run
  together.

The code then checks what it can: every dependency is a step in the plan, no step depends
on itself or lists a dependency twice, and there is no cycle. It cannot check
whether a needed dependency was forgotten.

### How is the plan validated?

| Checked | Rule |
| --- | --- |
| Size | At least one step, and at most 10 (a setting) |
| Ids | Not empty, and unique |
| Agent and action | The agent exists, and it offers that action |
| Input | Not empty |
| Dependencies | Each is a step in the plan, is listed once, and is not the step itself |
| Order | No cycle (section 2) |

**When a plan breaks a rule,** the planner gets the task, the rejected plan and the list of problems in a fresh call. An answer that does not fit the plan structure at all is a provider error and fails the task at once (section 4).

**What validation cannot see:** whether the plan makes sense. A forgotten dependency, a vague instruction or a missing step passes every rule, because these are matters of meaning. The prompt's rules and its example only reduce the risk. With more time: a second LLM call that reviews the plan.

### Alternatives considered

- **Deciding the next step after each result (a ReAct-style loop), instead of planning everything first.** Rejected: running steps in parallel needs all the dependencies known in advance, and a whole plan can be validated before any agent call is paid for.
- **Rejecting a step that no other step depends on.** This was in an earlier draft and was dropped: such a step is a final step, and its output goes to the synthesizer.
- **Letting the planner decide which steps run at the same time.** Rejected. The planner
  would then write two things: which step depends on which, and which steps run together.
  The two can contradict each other. For example: "step 3 depends on steps 1 and 2" and
  "steps 1, 2 and 3 run together". So the planner writes only the dependencies, and the
  code works out from them which steps can run together.

---

## 2. Dependency Management

**Approach chosen:** A dependency means two things: order and the output of the previous step. A step starts only when every step it depends on has completed, and it receives the outputs of exactly those steps.

**Data passing:** The outputs of a step's dependencies, content and sources, go into that step's request. A step that no other step depends on is a final step; its output goes to the synthesizer.

**Cycle detection:** When the plan is validated, the code sorts the steps into rounds by their dependencies (a topological sort). A round that can place no step while steps remain means a cycle. The plan is rejected before any agent runs, and goes back to the planner for repair.

### Execution ordering

A step never waits for a step it does not depend on. Example: in the assignment's plan, step 3 starts when steps 1 and 2 complete, even if step 4 is still running.

### Passing outputs between steps

In the assignment's plan, step 3 receives the outputs of steps 1 and 2, and step 5 receives those of steps 3 and 4.

### Circular dependency detection

The code sorts the steps into rounds by their dependencies.
- Keep one set of steps already marked as done. It starts empty.
- Each round, a step is free if all its dependencies are in the set. Add all free steps to the set.
- A round that adds nobody while steps remain outside means there is a cycle.
- When the set contains every step, there is no cycle.

### Other dependency problems

- Caught when the plan is validated, before any agent runs: a dependency on a step that is not in the plan, a step that depends on itself, the same dependency listed twice.
- Not caught: a dependency the planner forgot. The step runs without the data it needs;
  validation cannot see it. With more time: a second LLM call that reviews the plan before
  any agent runs, and asks one question for each step: does this step have every output it
  needs? A plan that fails the review goes back to the planner, like a plan that breaks a
  rule. Not built.
- At run time: a step that others depend on fails. Its dependents are marked skipped (section 4).

---

## 3. Parallel Execution

**Approach chosen:** Execution is driven by dependencies, as asyncio tasks in one process. Each time a step completes, every step whose dependencies are all complete starts at once; no step waits for a step it does not depend on.

**Concurrency limit:** 5 simultaneous LLM calls for the whole system, with one `asyncio.Semaphore`. It is a setting. It is shared by all tasks because the API key and its rate limits are shared.

**Error handling:** A step catches its own failure and returns it; it never raises into the run. The steps running beside it finish and keep their outputs, the steps built on it are skipped, and every other step still starts.

### Identifying parallelizable steps

**Parallel groups:** the rounds of the cycle check (section 2). In the assignment's example: steps 1, 2 and 4, then 3, then 5. They are computed once, when the plan is validated, and stored for display. Execution does not read them.

**Why not group by group:** running the stored groups one after another is simpler, but one slow step would hold back steps that do not depend on it.

**Sequential execution** There is no special mode for sequential execution. I have one rule: a step starts when all
the steps it depends on are done. If every step depends on the step before it, only one
step can start each time, so the steps run one after
another.

**How the code knows a step is done:** Every running step is an asyncio task. The loop
waits on all the running steps together with `asyncio.wait(..., FIRST_COMPLETED)`, so it
wakes up as soon as one of them finishes. Then it checks again which steps have all their
dependencies done, and starts them.

I did not use `asyncio.gather` on a whole group. `gather` waits for every step in the
group. In the assignment's example, step 3 needs only steps 1 and 2, but with `gather` it
would also wait for step 4.

### Managing concurrent LLM calls

**Why a limit of 5:** Claude limits requests and tokens per minute for each API key. Going over returns 429 errors, and retries make it worse. A normal plan runs 3 or 4 steps together, so 5 does not slow a single task down.

**Why async:** Almost all the time is spent waiting, for Claude and for the database. A
call to Claude takes 20 to 95 seconds, and during that time the server only waits for the
network. With async, a step that is waiting gives the server back, so one thread can wait
on many calls at once and still answer other requests. The work my own code does, such as
validating a plan, takes milliseconds. Threads or separate processes would help only if
the work were heavy computation, and it is not.

### Combining results

A final step is a step that no other step depends on. When the plan is done, the outputs
of all the final steps go to the synthesizer, each with its step id and agent name,
together with the goal, the constraints and the output format. The synthesizer is one LLM
call that always runs, also when there is only one final step, and it writes the one
result. Its answer also says which step each part came from, and where the steps
disagreed. If some steps failed, it still runs when at least one final step completed,
and the result is marked as partial (section 4).

---

## 4. Failure Recovery

**Approach chosen:** Retry the call, then skip what depended on it, then see whether a result is still possible. There is no re-planning,
because a step usually fails because of the provider, and a new plan does not fix that.
Instead, the steps that depend on the failed step are skipped, the others continue, and the client gets a partial result.

**Retry logic:** It depends on the type of error (the table below). One request gets 6 calls at most, and the same rules cover every LLM call: planner, steps, summaries and synthesizer.

**Partial results:** The outputs of completed steps are always kept. If at least one final step completed, the task ends as `completed` with `partial: true` and a list of the missing steps. If none did, the task is `failed`.

### Retry the step?

Yes, if the same call can work the next time.

| Error | Attempts | Wait |
| --- | --- | --- |
| Rate limit, server error, connection error | 3 | About 5, then 20 seconds |
| Timeout | 2 | None |
| Claude is overloaded | 4 | About 15, 30, then 60 seconds |
| Rejected request, refusal, invalid or cut-off answer, a bug in our code | 1 | |

- **The waits are long** because rate limits are counted per minute; after 1 or 2 seconds the call would mostly fail again.
- **A timeout gets only 2 attempts** because each one can take 5 minutes.
- **The Claude SDK's own retries are off.** They would not show in the trace, and would multiply with ours.
- **A retried step shows the sum of its attempts:** tokens and time are added up, and `attempts` says how many calls there were. The waits are not counted.

### Skip and continue?

Yes. Every step that depends on the failed step, directly or through other steps, is marked `skipped` with the reason. All the other steps continue.

### Fail the entire task?

Only when there is nothing to write a result from: planning failed, no final step completed, or the synthesizer failed. The client reads the reason in `error`. The details of an unexpected error go to the log only.

A server restart or a passed deadline also fails the task (see "Cancel and Restart" in docs/design-notes.md).

### Ask the planner to re-plan?

No. Re-planning is not built.

### Alternatives considered

- **Failing the task when any final step is missing.** Rejected: the client would lose the final outputs that did complete.
- **Returning the raw step outputs when the synthesizer fails.** Rejected: it would skip the output format and the word limit.
- **Retrying inside a wrapper around the provider.** Rejected: the failed attempts would be hidden, and their tokens would not be counted.

---

## 5. One Thing I Would Do Differently With More Time

**The work on a task runs as asyncio tasks inside the API server.** With more time I would move it to a durable queue with separate workers, where each step has an owner and a sign of life.

What the current choice costs today:
- A crash or a restart fails every unfinished task. The calls that were running are paid for and lost, and there is no automatic resume.
- Only one server is correct. A second server could not tell whether a `running` step still has a live owner.
- The API and the work cannot be scaled apart.

Why it was still right for this assignment: a reviewer runs the whole system with one command, and every step is already stored, so the move to a queue changes who runs a step, not what is stored.

**Also left out:**
- A second LLM call that reviews the plan.
- Skipping the synthesizer when one final step already meets the format. In a real run it was $0.29 of the task's $0.76.
- Repairing an invalid or cut-off answer by passing the failure reason to the LLM. Today it fails the step on the first attempt.
- An LLM-written explanation of a failed task. Today the client reads the system message.

**The assignment's nice-to-have features:** none of the four is built: dynamic re-planning, agent capability matching, cost estimation before execution and streaming intermediate results. The planner does choose each step's agent from the listed capabilities, and validation checks the choice.

---

## Context Management

**Approach chosen:** Each step gets only what it needs: its own instruction, the task's constraints and the outputs of the steps it depends on.

### Passing information between agents

The code passes it. The request of a step has four tagged sections: the action, the instruction, the constraints and the outputs of its dependencies. Each output comes with its step id, its agent and its sources, so a writing step can cite them.

A step does not see the output of a step it does not depend on. In the assignment's example, the writing step gets the comparison and the code examples, not the raw research.

### Summarizing intermediate results

An output above 20,000 characters (a setting) is replaced by a summary, written by one extra LLM call just before the next step runs.
- **The next step is told it is a summary,** and gets the full output's sources.
- **The synthesizer and the trace always get the full output,** because the synthesizer writes the final text.
- **A summary that fails fails the step that needed it,** after the usual retries (section 4).
- **Known cost:** an output that two steps depend on is summarized twice, because the summary is not stored.

### Staying within token limits

- **Input:** a plan has at most 10 steps, and one answer has at most 21,000 tokens. Even all the outputs together stay far below the model's window of a million tokens.
- **Output:** 21,000 tokens for each call, the model's reasoning included. This is the most the SDK allows without streaming.

There is no token count before a call. A request that is still too long fails its step.

### Alternatives considered

- **Writing the summary once and storing it on the step.** Rejected for now: it needs a new column and a wait in the execution loop, for a rare case.
- **Every agent returns a summary next to its output.** Rejected: it adds a field the assignment's format does not have, and pays for a summary on every step.
- **Cutting the text without an LLM call.** Rejected: a cut cannot tell what matters.

---