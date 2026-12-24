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

The planner decides them by one test: a step depends on another only when it needs that step's output.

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
- **Letting the planner write the parallel groups.** Rejected: they could disagree with the dependencies. The planner writes the dependencies only, and the code computes the groups from them.

---

## 2. Dependency Management

**Approach chosen:** A dependency means two things: order and data. A step starts only when every step it depends on has completed, and it receives the outputs of exactly those steps.

**Data passing:** The outputs of a step's dependencies (content and sources, tagged with step id and agent) go into that step's request. A step no other step depends on is a final step; its output goes to the synthesizer.

**Cycle detection:** When the plan is validated, the code sorts the steps into rounds by their dependencies (a topological sort). A round that can place no step while steps remain means a cycle. The plan is rejected before any agent runs, and goes back to the planner for repair (section 1).

### In detail

**Execution ordering:** a step starts only after all its dependencies have completed. A step never waits for a step it does not depend on. Example: in the assignment's plan, step 3 starts when steps 1 and 2 complete, even if step 4 is still running.

**Cycle detection:** the code sorts the steps into rounds by their dependencies.
- Keep one set of steps already marked as done. It starts empty.
- Each round, a step is free if all its dependencies are in the set. Add all free steps to the set.
- A round that adds nobody while steps remain outside means there is a cycle.
- When the set contains every step, there is no cycle.

This runs on paper, before any agent runs. A plan with a cycle goes back to the planner for repair (section 1).

**Other dependency problems:**
- Caught when the plan is validated, before any agent runs: a dependency on a step that is not in the plan, a step that depends on itself, the same dependency listed twice.
- Not caught: a dependency the planner forgot. The step runs without the data it needs; validation cannot see it (section 1).
- At run time: a step that others depend on fails. Its dependents are marked skipped (section 4).

---

## 3. Parallel Execution

**Approach chosen:** Execution is driven by dependencies, as asyncio tasks in one process. Each time a step completes, every step whose dependencies are all complete starts at once; no step waits for a step it does not depend on.

**Concurrency limit:** 5 simultaneous LLM calls for the whole system, with one `asyncio.Semaphore`. It is a setting. It is shared by all tasks because the API key and its rate limits are shared.

**Error handling:** A step catches its own failure and returns it; it never raises into the run. The steps running beside it finish and keep their outputs, the steps built on it are skipped, and every other step still starts.

### In detail

**Why not group by group:** running the stored groups one after another is simpler, but one slow step would hold back steps that do not depend on it.

**Parallel groups:** the rounds of the cycle check (section 2). In the assignment's example: steps 1, 2 and 4, then 3, then 5. They are computed once, when the plan is validated, and stored for display. Execution does not read them.

**Sequential execution** is not a separate mode: when every step depends on the one before it, the steps run one after another.

**Why async:** almost all the time is spent waiting, for Claude and for the database. While one step waits, the other steps and requests go on.

**One background work per task:** planning, execution and synthesis run as one asyncio task, so cancelling a task cancels one thing.
- Alternative: one per stage. Rejected because between two stages the task would have no owner.

**Why a limit of 5:** Claude limits requests and tokens per minute for each API key. Going over returns 429 errors, and retries make it worse. A normal plan runs 3 or 4 steps together, so 5 does not slow a single task down.
- A step is marked `running` before its call gets a slot, so `running` does not mean that its call was sent.

**Why the other steps finish after a failure:** their calls are already paid for, so their outputs are kept.
- An unexpected error in our own code is handled the same way: it fails that step only, with a fixed sentence, and the details go to the log.
- An unexpected error outside a step fails the task, with the fixed sentence of its stage, so no task is left unfinished.
- A running step is cut only by a cancel, a restart, the task's deadline or a run that stops (see "Cancel and Restart").

**Tests:** they check state and not times, because times change with the load of the machine.
- Two independent steps must be running at the same moment before either is released.
- Four independent steps under a limit of 2 never have more than 2 calls running.
- Step 3 starts while step 4 is still running.
- A chain plan runs in order.

---

## 4. Error Handling

**Approach chosen:** Retry, then skip, then decide. A failed LLM call is retried by its type of error. A step that fails for good skips only the steps built on it. The task fails only when no final step completed. There is no re-planning.

**Retry logic:** Rate limit, server error and connection error: 3 attempts, waiting about 5 and 20 seconds with jitter. Timeout: 2 attempts, no wait. Overload: 4 attempts, waiting about 15, 30 and 60 seconds. Rejected requests, refusals, invalid or cut-off answers and bugs in our own code are not retried. At most 6 calls for one request. The policy is one pure function, and it covers the planner's, the synthesizer's and the summary calls too.

**Partial results:** The outputs of completed steps are always kept and readable in the trace. When at least one final step completed, the synthesizer writes the result from the completed final outputs, and the task ends as `completed` with `partial: true` and `missing_steps`. When none completed, the task is `failed`.

### Retry the step?

Yes, when the same call can succeed the next time. It depends on the type of error:

| Error | What we do |
| --- | --- |
| Rate limit (429), server error (5xx), connection error | 3 attempts in total. Wait about 5, then 20 seconds. |
| Timeout (300 seconds, a setting) | 2 attempts in total, no wait. |
| Claude is overloaded (529) | 4 attempts in total. Wait about 15, 30 and 60 seconds. No other LLM provider is tried. |
| Rejected request, wrong key, spending limit | No retry. It will not fix itself. |
| Claude declines the request (a refusal) | No retry by us. The API first tries another Claude model inside the same call (a beta feature). |
| Invalid or cut-off answer | No retry today. A repair is designed, not built (below). |
| An unexpected error in our own code | No retry. A bug does not go away by itself. |

**Why these counts and waits:**
- Rate limits are counted per minute, so a wait of 1 or 2 seconds would mostly fail again. A random addition of up to a quarter of the wait stops steps that failed together from retrying at the same instant.
- A timeout gets two attempts, because three would hold a step for 15 minutes.
- An overload gets the longest waits, because an outage needs time to pass.
- Each kind of error counts its own attempts, and the cap of 6 calls stops an unlucky mix. A step that receives long outputs can add up to 6 calls for each summary.
- The numbers are constants in one file and not settings, because nobody tunes them per deployment.

**Where the retry code sits:** the policy is a pure function in `app/domain/failure_policy.py`. It gets the kind of failure and the attempts made, and answers "send again after N seconds" or "give up". One helper, `RetriedCalls`, applies it to every LLM call of a task.
- Alternative: a wrapper around the provider. Rejected because it hides the failed attempts from the caller, so their tokens could not be recorded.
- Alternative: the retries of the Claude SDK. Switched off, because they would not show in the trace and would multiply with ours.
- The provider turns each SDK error into one of our own typed errors, named by what the policy can do about it. A spending limit arrives as a 429, for example, but waiting does not lift it, so it is a rejected call.

**Tokens and time of a retried step:** the step shows the sum over all its calls, and their number in `attempts`, a key we add to the assignment's format. The waits are not counted in its time.

**Repair of an invalid or cut-off answer (designed, not built; ticket 05.04):**
- An invalid answer goes back to Claude with its problems, 2 repairs at most. A cut-off answer gets one more call that asks for a shorter answer.
- Until then, both fail the step on the first attempt. This is acceptable because structured output makes an invalid answer rare, and the output limit is at its maximum.

### Skip and continue?

Yes. Only the steps built on the failed step are skipped.

**After the final failure of a step:**
- Every step that depends on it, directly or through other steps, is marked `skipped` in the same transaction, with the reason "Skipped because step 'X' failed.". Every other step continues.
- `failed` means the step ran and failed. `skipped` means it never ran. `cancelled` means it was stopped before it finished, through no failure of its own. The step statuses are ours, separate from the assignment's task statuses.

### Fail the entire task?

Only when there is nothing to write a result from.

**Partial results:**
- If at least one final step completed, the task ends as `completed` with a partial result. The synthesizer gets only the completed final outputs, is told what is missing, and must not fill the gap from its own knowledge.
- If none completed, the task is `failed`, and the outputs that did complete stay in the trace.
- Alternative: fail when any final step is missing. Rejected because a failure that leaves the other final steps whole is exactly the case for a partial result.
- `completed` is the assignment's only status with a result, so a partial result is marked inside `result`, not by a new status.

**A failure during planning or synthesis:**
- The same retries apply. When they run out, the task fails and the reason names the last error. Completed step outputs stay in the trace.
- Exception: a word-limit repair that fails does not fail the task. The last valid result is kept.
- Alternative: return the raw step outputs when the synthesizer fails. Rejected because it would skip the output format and the word limit.
- With no API key the service still starts, and each task fails at planning with a reason that says so. Alternative: refuse to start. Rejected because a reviewer would see a crashed container and not a reason.

**Failure response to the client:** a failed task has a clear message in `error`. An unexpected error gives one fixed sentence, and its details go to the log only, because they can hold what a client must not see.
- Designed, not built (ticket 05.05): a second field, `error_explanation`, written by one extra LLM call for a task that fails during execution or synthesis. The call gets no retries and 30 seconds, and is not made when Claude itself is down. `error` is then all the client gets, as today.

### Ask the planner to re-plan?

No. Most failures are of the LLM call and not of the plan, so a new plan would meet the same error. It would also cost another planner call, and the new plan would have to be matched to the steps that already completed.

### Other failures

**Output guardrail:** every answer is checked with a Pydantic model before it is used. The structure is enforced by Claude's native structured output, and the model checks what a schema cannot, such as content with nothing in it.
- Alternative: ask for JSON in the prompt and parse the text. Rejected because it needs a repair loop for malformed output.
- Alternative: the SDK helper `messages.parse`. Rejected because it validates before our code can read the stop reason, so a refused or cut-off answer would be reported as an invalid one.

**The database fails while an output is saved:** no retry. Only that step fails. A retry would be a second failure policy, and the assignment's error handling is about agents.

**Server crash or restart:** the work on a task lives in memory, so a restart loses it. At startup, before the first request, every unfinished task is marked `failed`. The outputs of its completed steps are kept (see "Cancel and Restart").
- Not built: an automatic resume that runs only the steps that are left (ticket 08).
- Why no Redis queue: with one server, the database already holds every step, so a recovery at startup is enough.

**Known limitation:** the recovery is correct for one server only. A step marked `running` looks the same whether its server died or another live server is running it. The fix is to record who holds each step and when it last gave a sign of life, or to use a durable queue (section 5).

---

## 5. One Thing I Would Do Differently With More Time

**The work on a task runs as asyncio tasks inside the API server.** With more time I would move it to a durable queue with separate workers, where each step has an owner and a sign of life.

What the current choice costs today:
- A crash loses every step that was running. Their calls were paid for and their answers are gone.
- A restart fails every task that had not ended. This includes a deploy, and a code edit under `docker compose watch`. The automatic resume (ticket 08) is not built.
- Only one server is correct. A step marked `running` looks the same whether its server died or another live server is running it, so a second server would fail, or run again, the work of the first.
- The API and the work share one process, so the API cannot fall while the work continues, and the work cannot be scaled apart from the API.

Why it was still the right choice for this assignment: one process, no broker and no worker to start, so a reviewer runs the whole system with one command, and every test runs in-process with no real waiting. The state needed to resume is already stored step by step, so the move to a queue changes who runs a step, not what is stored.

**Also left out:**
- Re-planning when a step fails.
- An LLM critic pass over the plan.
- Skip the synthesizer when one final step already meets the format (see "Result Synthesis").
  - Measured in the real run of the assignment's example (24 Dec 2026): the synthesizer was $0.29 of the task's $0.76 and 96 of its 229 seconds, with one final step. Most of it was reasoning spent on trimming 110 words.
- Repair an invalid or cut-off answer (ticket 05.04, designed in section 4): send an answer that breaks a content rule back to the model with what was wrong, and ask again, shorter, for an answer cut off by the output limit. Today both fail the step on the first attempt.
- An LLM-written explanation of a failed task (ticket 05.05, designed in section 4, "Failure response to the client"), next to the system message. Today a failed task has the system message only.
- Read the API's `retry-after` header on a rate limit and wait as long as it says, in place of the fixed waits (section 4). Left out because it means carrying response headers through the typed errors, which today carry only a message.

**The assignment's nice-to-have features:** none of the four is built.
- Dynamic re-planning on failure: not built. The plan is fixed once it is validated.
- Agent capability matching: only what the design already needs. The planner is given each agent's capabilities and chooses the agent of every step; validation rejects a plan that names an unknown agent or an action its agent does not offer. There is no separate matching of steps to agents in code.
- Cost estimation before execution: not built. The cost is reported after the fact, as token totals.
- Streaming intermediate results: not built. A client reads the progress and the trace by polling `GET /tasks/{id}`.

---

## Overall Architecture

**Approach chosen:** Plan-and-execute (also called orchestrator-workers). The LLM plans once, and the code executes the plan.

**Why:**
- The whole plan is visible before any agent runs, so it can be validated.
- Dependencies are known up front, so independent steps can run in parallel.
- Cost is predictable and the execution trace is a clear list of steps.

**Trade-off:** The plan is frozen. If a step discovers something unexpected, nobody changes direction. A ReAct-style agent reacts to every result, but it runs step by step, its cost is hard to cap, and it can loop.

**Middle ground (with more time):** ask the planner for a new plan when a step fails.

---

## Planner Details

Two more alternatives to the planning described in section 1:
- **A closed list of agents and actions in the answer schema.** Rejected: our schema would not tie each action to its agent, so the check in code is needed anyway, and the rule would live in two places.
- **Repairing a plan by continuing the conversation.** Rejected: a fresh call holds everything the planner needs, and the fake provider can test it like any other call.

---

## Context Management

**What each agent receives:**
1. Its own system prompt.
2. Its instruction (the step input).
3. The outputs of the steps it depends on. Not "whoever ran before it".
4. The task constraints (word limit, tone, format).

**What it does not receive:** outputs of steps it does not depend on. For example, the writing step gets the comparison and the code examples, not the raw research.

**The step request:** four tagged sections, always in the same order: the action, the instruction, the constraints and the outputs of the dependencies.
- For each dependency the last section holds the step id, the agent name, the `content` and the `sources`, in the order the step lists its dependencies. The sources are passed on so that a writing step can cite them.
- `confidence` is not passed on. It is weak evidence and no agent should decide by it.
- The section is always present. A step with no dependencies gets a fixed sentence there, so one description of the request is true for every agent and every step.

**Summaries of long outputs (built in a reduced form; ticket 04.04):** when a step's request is built, each dependency output that is too long is replaced by a summary, written by one extra LLM call.
- Too long means more than 20,000 characters of `content`. The limit is a setting (`SUMMARY_THRESHOLD_CHARACTERS`). It is measured in characters because that needs no tokenizer, and because the output token count the provider reports includes the model's reasoning, so it does not measure the text.
- The number is an estimate, to tune after a real run. A lower limit was considered (8,000 characters, about 1,300 words) and rejected: a detailed analysis can reach it, and the writing step would then get a summary instead of the full comparison.
- The summary is written inside the run of the step that receives it and is stored nowhere. The execution loop and the step table are unchanged.
- Known cost: an output with two dependents is summarized twice. The alternative, the first design, writes the summary once, right after the step completes, and stores it on the step. It needs a new column and a wait in the execution loop, for a case that needs both a very long output and two steps that read it.
- The receiving step gets the summary marked `summary="true"`, with the `sources` of the full output unchanged.
- A failed summary call is sent again under the same failure policy as every call. When the policy gives up, the receiving step fails, with a reason that names the summary; its own call is never sent, so its `attempts` is 0.
- Each attempt is a row in `llm_calls` with the role `summarizer`, so `total_tokens` counts it. It is not in the receiving step's `tokens_used`, `attempts` or time.
- Not handled: the length of the summary itself is not checked, and several long outputs are summarized one after another.
- Only the dependent steps get the summary. The synthesizer and the execution trace always get the full output, because the synthesizer writes the final text.
- The call has its own prompt. It is not a step of the plan and not the research agent's `summarize` action, so the planner does not know about it.
- Alternative: every agent returns a summary next to its content. Rejected because it adds a field the assignment's output format does not have, and pays for a summary on every step.
- Alternative: cut the text with no LLM call. Rejected because a cut cannot tell what matters.

**Model:** one setting for every role (planner, agents, synthesizer), with `claude-opus-5-5` as the default. It is changed in the environment, not in the code.
- Alternative: a stronger model for the planner and a cheaper one for the agents. That is a real saving, but a second setting and a second thing to tune; the provider interface allows it later without changes.

**Output limit:** one setting, 21,000 tokens by default, which is also the most it can be set to.
- The limit includes the model's reasoning, not only the text of the answer.
- Why the upper bound: the Claude API accepts a larger limit only for a streamed call, and the service does not stream. Above the bound the SDK refuses the call before sending it, so a bad value is rejected when the settings load.
- Alternative: stream every call. It lifts the bound, but it is more code in the provider for a limit the service is not near.

**Why the two limits were raised (24 Dec 2026):** the first real run of the assignment's example task came too close to both. The timeout was 120 seconds and the output limit 16,000 tokens.
- The synthesizer's call took 95.8 seconds and used 13,539 output tokens: 80% of the timeout and 85% of the output limit. Either limit on that call fails the whole task after every step was paid for.
- About 72% of those output tokens were reasoning, not the answer. The answer itself is about 3,800 tokens, measured by counting the tokens of the same text; the rest is the remainder, since the service does not store the reasoning count the API reports.
- The cause: the writing step delivered 1,568 words against a limit of 1,500, so the synthesizer had to trim 110 words instead of preserving the text.
- Now: 300 seconds and 21,000 tokens. The same call would use 32% of the timeout and 64% of the output limit. Both are settings and cost nothing unless used; a call that hangs holds one of the five slots for longer.
- The writing agent's prompt now tells it to aim for about 10% under `max_words`, so the synthesizer rarely has to trim. The check and the repair on the synthesizer's output are unchanged. The effect is not measured yet.
- Not done: a lower reasoning effort for the synthesizer (the documentation gives no number for what it saves, and a worse trim costs a full repair call), fast mode (double the price for speed only), and streaming.

**What the model writes and what the code measures:** the model returns only `content`, `sources` and `confidence`. The code adds the step id, the agent name, the status, the tokens used and the execution time.
- `execution_time_ms` is the time the LLM call itself took. The provider measures it around its own call, so the time a step waited for a free slot under the concurrency limit is not counted. Alternative: wall time including the wait; rejected because the number would then change with the load of the system and not with the step.
- `confidence` is the model's own estimate against a short rubric in the prompt. It is weak evidence and is not used to make decisions.

**What is stored for a step:** the output (only what the model wrote), the input tokens and the output tokens in two columns, the execution time, the start and end times, and the error of a failed step. Each change of a step is saved as it happens, in its own commit.
- `tokens_used` is not stored. It is the sum of the two token columns, so the assignment's output format is built from the stored step with nothing left out.

**Tokens and time of a failed call:**
- `execution_time_ms` is always the real time the call took, measured by the code, also for a call that failed or timed out. It is never 0 for a call that was made.
- `tokens_used` is 0 only when the provider returned no response. When a response arrived and was rejected (invalid answer, cut off, refused), its token counts are recorded and counted in the totals, because those tokens were paid for.
- Every LLM call reports its numbers as one value (input tokens, output tokens, duration): on the answer when the call succeeded and on the typed error when it failed. A caller therefore stores the numbers of a failed call exactly as it stores those of a successful one. Removing the API key from an error's message keeps the numbers.
- A step that stopped on an unexpected error in our own code has the time since its last call started, measured by the service, added to what its earlier attempts used. Unlike the time of a call, this time includes any wait for a free call slot. Cost: if a response had already arrived when the bug hit, its tokens are not recorded, because an unexpected error carries no numbers.

**Token totals of a task:** the result returns three numbers. `total_tokens` is the assignment's field: input plus output tokens of every LLM call of the task. Next to it are `total_input_tokens` and `total_output_tokens`.
- "Every LLM call" means the steps, the planner (its repair calls included, also the ones whose plan was rejected), the summaries of long outputs and the synthesizer. A call that was cut by a cancel, a restart or the task's deadline is not in the totals, because the provider never reported it; the totals of such a task are a lower bound.
- Why the two extra numbers: input and output tokens are priced differently, so the sum alone cannot give the cost of a task.
- Each of these calls stores its input and its output tokens separately, never only their sum, so the three totals are added up from what is stored: the step rows, and one row in `llm_calls` for each call that is not a step.
- The totals are computed when they are read, so a task that is still running returns what was used so far.
- Alternative: count only the steps. Rejected because the number would not answer what the task cost.
- Cost: `total_tokens` is larger than the sum of `tokens_used` over the execution trace, which holds the steps only.

---

## Task Submission and Storage

**Submit response:** `POST /tasks` returns `202 Accepted` with the task id and its status.
- 202 says "stored, the work happens later", which stays true in every stage.
- The status in the response is `pending`. Planning starts in the background right after, so the response never waits for the planner; the task becomes `planning` a moment later. The assignment's example shows `planning` in this response, and this is a deliberate difference: the response reports what is stored at that moment.

**Task id:** a UUIDv7 generated by the application.
- A malformed id is rejected with 422 before any query runs. A well-formed id that does not exist returns 404.
- Alternative: an auto-increment integer, which lets anyone enumerate tasks.

**Input validation:**
- `goal` is required, with a maximum length.
- The three constraints from the assignment are typed (`max_words`, `tone`, `include_code_examples`). Unknown constraint keys are accepted and stored, because the assignment defines constraints as open JSON.
- `output_format` is a closed list (`markdown`, `text`), so the synthesizer never receives a format it cannot produce.
- `deadline` is optional, in seconds: see "Deadline of a task" below. It was added only once the service enforced it; a field that nothing honours would be a silent lie in the API.

**Read response:** `GET /tasks/{id}` returns the task with its `plan`, `progress` and `execution_trace` (see "Progress, Trace and Result"). The rule while building was that a field appears only once something produces it, never as zeros or an empty list.
- `plan` is `null` until a valid plan is stored, then `steps` and `parallel_groups` in the assignment's format, with each step's status.
- The step table grew with the stages: each stage added the columns it uses in its own migration (output, tokens and timings with execution, `attempts` with the retries, the `cancelled` status with cancel).

**Transactions:** one database transaction per request, committed when the request succeeds and rolled back when it raises. Repositories never commit.
- Alternative: each repository function commits its own change, which can leave a use case half-saved.
- The background executor cannot use a request's session, so it takes its own from the same session factory and commits after each step.

**Migrations:** the API container runs `alembic upgrade head` before it starts serving.
- One command starts the project for a reviewer.
- Limitation: two instances starting together would race on the migration. With one container this cannot happen.

**Tests:**
- They run against a real PostgreSQL in a throwaway container, with the schema built by the same migrations. SQLite would hide PostgreSQL-only behaviour, and a broken migration fails the tests.
- Each test works with really committed data and the tables are emptied after it. Wrapping a test in a transaction and rolling it back is faster, but it breaks once the background executor opens its own sessions.
- Cost: the tests need Docker and run one at a time.
- The fake provider is passed to the application when it is built. A test waits for background planning through the task runner, never with a sleep.
- Plan validation and the parallel groups are tested as pure functions, with no database and no provider.

---

### Deadline of a task

**Status:** Built.

**Chosen:** `deadline` is an optional top-level field of the task submission: a positive
whole number of seconds, counted from the moment of submission. The service computes the
absolute time once, stores it as `deadline_at` and shows it on `GET /tasks/{id}`.

**Alternative considered:** an absolute time in ISO 8601 with a UTC offset.

**Why seconds:** a length of time cannot be in the past, needs no timezone and does not
depend on the client's clock. The assignment names the field and gives no format. The
absolute time is stored so the client can read it and so it is fixed once, at submission.
The limit does not survive a restart: restart recovery fails every unfinished task.

**What the deadline covers:** the whole task, from submission to the stored result:
planning, every step, the waits for a call slot, the retry waits and synthesis.

**When time runs out:** the task ends as `failed` with the reason "The task did not finish
before its deadline." Calls that are running are cut at once and their steps become
`cancelled`; steps that had not started stay `pending`. The outputs of the completed steps
stay readable in the trace.

**Why no partial result:** it would need one more synthesizer call after the deadline has
already passed, and that call took 95.8 seconds in a real run, so the deadline would not
hold.

**No deadline sent:** the task has no overall limit, as before. It is bounded only by the
limits on each call (300 seconds) and each step (6 calls).

**The planner and the agents are not told.** The deadline is enforced by the service. A
model cannot know how long a step takes, so telling it would only produce guesses.

## Result Synthesis

**Approach chosen:** the synthesizer is one LLM call that always runs after the steps, also when the plan has a single final step.
- Why: one path in the code, and the output format is always enforced. The agents receive the constraints but not the output format.
- Its prompt tells it to preserve the text when there is one final output, and not to rewrite it.
- It receives the goal, the constraints, the output format, and the full outputs of the final steps only, each with its step id and agent name.
- Trade-off: simplicity against one extra call. With a single final step the call re-reads a text that is already written.
- With more time: skip the synthesizer when one final step already meets the format.

**The word limit:** the check of `max_words` runs on the synthesizer's output, not only on the writing step, because that is the text the client receives.
- The code counts the words: runs of characters separated by whitespace, code and headings included. `word_count` in the result is this count, never the model's own claim.
- A result above the limit goes back to the synthesizer in one fresh call, two times at most, as with the planner. The repair request states the text, the `max_words` value from the task's constraints, the count the code measured, and how many words must be removed, so the synthesizer never has to infer the limit.
- If the result is still too long after two repairs, the task ends as `completed` with the real `word_count`. Alternative: fail the task. Rejected because the steps the result is written from succeeded, and a result a few words over the limit is worth more to the client than no result; the real count is visible.
- A repair call that fails, for any reason, does not fail the task. The last valid answer is kept, no further repair is tried, and the task ends as `completed` with its real `word_count`. "Any reason" covers a provider error, an answer of the wrong structure, and an answer that names a step the synthesizer was not given. Why: the answer in hand is valid apart from its length and is already paid for, which is the same reason as above. Only a failure of the first synthesizer call fails the task. The failed repair is still recorded in `llm_calls` and counted in the totals, and it is written to the log.
- Content that is empty or only whitespace is an invalid answer, on the first call and on a repair.

**Provenance and conflicts:** the synthesizer's answer is a fixed structure with three parts: `content`, `provenance` (for each step that contributed: its id and a sentence on what was taken from it) and `conflicts` (where outputs disagreed, with the ids of the steps, and what was chosen). Both lists are returned in `result`, next to `content`, `format` and `word_count`.
- Alternative: markers inside the text. Rejected because they clutter the result and a test cannot check them.
- Check in code: every step id in `provenance` and in `conflicts` must be a step whose output was given to the synthesizer. A model that names a step it never saw is inventing. An answer that fails this check is treated as an invalid answer, like any answer that breaks a content rule.
- The code adds two things to each provenance entry: the agent name, and `built_on`, the steps that step depends on, directly or through other steps. Both come from the plan, so they are facts. This is how the chain behind a final step is shown, for example research, then comparison, then writing.
- The sentence in each entry is the model's report, not a verified fact. The code checks that the named steps were given to the synthesizer, not that the text really came from them.

**Partial result** (decided on 24 Dec 2026; the rule is in section 4, "Partial results"): `result` has two more keys, `partial` and `missing_steps`, the ids of the failed and skipped steps.
- Neither is stored. Both are read from the statuses of the steps when the result is read, so they cannot disagree with the plan a client sees.
- `missing_steps` lists every failed and skipped step, in the plan's order. The synthesizer is told less: only the final steps with no output, because only those leave a gap in what it writes. Its section has its own name, `missing_final_steps`, so the two lists are not confused.
- The synthesizer must not name a missing step in `provenance` or `conflicts`. The code rejects an answer that names a step whose output it was not given ("Result Synthesis"), and that would lose a partial result that is already paid for, so the system prompt forbids it in words. Not measured in a real run. With more time: drop such an entry and keep the result.
- Both are always present: `false` and an empty list for a full result, so a client checks one shape.
- `missing_steps` holds ids only. The reason of each is in the execution trace.

---

## Progress, Trace and Result

**Execution trace:** one entry per step that has ended (completed, failed, skipped or cancelled), in the assignment's agent output format, ordered by the time the step ended.
- The planner and the synthesizer are not agents and have no entry. What they produced is shown elsewhere, as `plan` and as `result`; their tokens are in the totals.
- The entry of a failed step has the same keys, with `status: "failed"`, `output: null`, and one more key, `error`, with the reason. Only failed, skipped and cancelled entries have it.
- A skipped step also has an entry: `status: "skipped"`, `output: null`, zero tokens and time, and `error` naming the failed step it depended on. It is ordered by the time of the skip. A client sees from the trace alone why a step has no output.
- A cancelled step has an entry with `status: "cancelled"`, `output: null` and `error` saying what stopped it. Its numbers cover the calls that returned; the call that was cut is not in them.
- Every entry has one more key, `attempts`: how many LLM calls the step made. It is a key we add to the assignment's agent output format. Why: a step's tokens and time are the sums over its attempts (section 4), and without the count a client cannot tell a slow call from three calls. An added key does not break a client that reads the assignment's keys. A skipped entry has `attempts: 0`.

**Progress:** `total_steps`, `completed_steps` and `current_step`, as in the assignment.
- The assignment's `current_step` is one step id, but several steps can run at once. It is the first running step in the plan's order, and `null` when none is running. Every running step is visible in `plan.steps`, which shows each step's status.

**`GET /tasks/{id}/result`:** returns 200 in one shape for every task that exists. `result` is `null` until the task is `completed`; the trace, the token totals and `error` are always there.
- A task that failed or was cancelled still shows the outputs that completed, which is what keeping partial results is for.
- Alternative: 409 for a task that has not finished. Cleaner as REST, but it hides the partial outputs, and a client would have to handle two shapes.

**Total time:** `total_time_ms` is the time from submission until the task finished, as a clock measures it. It is what the client waited.
- The task stores `finished_at` when it reaches a final status. `total_time_ms` is `null` until then. `updated_at` is not used, because any later change to the task would move it.
- Alternative: the sum of the execution times of the calls. With steps running together it is larger than the wait, and it can be added up from the trace.

---

## Cancel and Restart

**Approach chosen:** Four events stop a step before it finishes: the user cancels the task, the run itself stops, the server restarts, the task's deadline passes. All four end the step as `cancelled`, through one function, and one rule holds after each: a task in a final status has no step in `running`.

**The step status `cancelled`:** "stopped before it finished, through no failure of its own". It has a finish time and a reason in `error`, and a trace entry with no output. Steps that never started stay `pending`.
- Alternative: mark such a step `failed`. Rejected because `failed` means the step ran and fell; a client could not tell a provider error from a cancel.
- Alternative: leave it `running`. Rejected because a client that polls would wait for a step nothing is working on.

**What a cut call records:** nothing. A cancelled step keeps the tokens and the time of its attempts that already returned (they are saved after each failed attempt) and records nothing for the call that was cut, because the provider never reports it. The same holds for the planner, the summaries and the synthesizer: a cut call gets no row in `llm_calls`.
- Cost: `total_tokens` of a cancelled task, and of a task that ran out of time, is a lower bound. The provider may bill for a call that was cut. The README says so.
- Alternative: estimate the tokens of the cut call. Rejected because a guessed number next to measured ones makes all of them doubtful.

**`POST /tasks/{id}/cancel`:** allowed in every status that is not final.
- Unknown task: 404, the same error as `GET`. Already `cancelled`: 200 with the same body, and nothing is written. `completed` or `failed`: 409 with a sentence that names the status.
- Alternative for a finished task: 200 with its real status. Rejected because the client asked for something that did not happen, and a 200 hides that.
- The response is `task_id`, `status` and `completed_steps`: the completed steps as full trace entries, in the order they finished. Failed, skipped and cancelled steps are not in it; they are in the trace of the task.
- During planning the planner call is cut and `completed_steps` is empty. During synthesis the synthesizer call is cut, every step is listed and no result is written.
- A cancelled task has `result: null` and `error: null`. No partial result is synthesized, unlike a failed task: the user asked to stop, so no further call is spent.

**Who writes `cancelled`:** the cancel request, not the background work.
- The request asks the task runner to cancel that task's work and waits until it has stopped. Then, in one transaction, it marks the task `cancelled` and closes its running steps, only if the task has not ended meanwhile.
- The work writes nothing when it is cancelled. Nothing in the service catches the cancellation, so one cancel cuts an LLM call, a wait between attempts and a wait for a call slot alike.
- Alternative: the work catches its own cancellation and writes the status. Rejected for two reasons: a shutdown cancels the work the same way and must not mark tasks cancelled, and a write inside a cancellation can itself be cut, which would leave the task half written.
- The request waits with no timeout of its own, and there is no "cancelling" status. Alternative: answer at once with a `cancelling` status. Rejected because it adds a status the assignment does not have and a second moment the client must poll for.
- Cost: a step whose save was in flight when the cancel landed is rolled back and counts as cancelled; its output is lost.

**A final status never changes:** the one function that changes a task's status refuses a write on a `completed`, `failed` or `cancelled` task, with one typed error.
- The check and the write are one SQL statement: an `UPDATE` that touches the row only while its status is not final, and reports whether it did. The database decides, so of two writers at the same moment only the first changes the row.
- Work that finds its task already ended stops quietly. Cancelling a task whose work has just ended it answers the 409 above.
- This is why two cancels at the same moment, or a cancel racing the end of the work, need no lock held by the service: whoever writes the final status first decided.
- Alternative: read the status, check it in Python and write. This is what was built first, and a review showed its gap: a cancel that arrived before the work was registered could answer `cancelled`, and work that had already read `pending` then wrote `planning` over it and ran the plan.
- Alternative: a lock around the task (`SELECT … FOR UPDATE`). Rejected because the conditional update gives the same result with no lock to hold across statements.

**Restart recovery:** at startup, in the `lifespan` and before the first request, every task in `pending`, `planning` or `executing` becomes `failed` with "The server restarted while the task was running.", and its running steps become `cancelled` with "The server restarted before this step finished."
- `pending` is included: a task whose work never started would otherwise wait for ever.
- Tasks in a final status are not touched.
- A clean shutdown writes nothing; only the next start marks the tasks. Alternative: mark them at shutdown. Rejected because a crash gets no shutdown, so the start has to do it anyway, and then it is done in one place.
- If the recovery itself raises, the server fails to start and Docker restarts it. Alternative: log and continue. Rejected because the server would then take new tasks while old ones still claim to be running.
- Cost: under `docker compose watch`, a code edit restarts the server and fails every running task.
- Correct for one server only (section 4, "Known limitation", and section 5).

**A save that raises:** a step whose output cannot be saved becomes `failed` with "The step's output could not be saved.", and the steps beside it finish. Its call is still counted.
- Before this, the save sat outside the step's error handling: one output the database refused (a NUL character, for example) stopped the whole run and left the steps beside it `running` on a failed task.
- Only when recording that failure raises too does the run stop. The place that then marks the task `failed` closes every step still `running` as `cancelled`, with the sentence of the stage that stopped, in the same transaction. If that fails as well, the database is down, and restart recovery picks the task up.
- Alternative: retry the save. Rejected as in section 4: it would be a second failure policy.
- Tested: the save that raises, through the API. Not tested: the case where recording the failure raises too; it needs a fault the API cannot cause.

---

## Logging

**Every line names its task, and no function is handed a task id for that.** The id is kept in a context variable, set where the work on a task begins and where a task is submitted or cancelled; a filter on the log handler copies it onto each line as `[task=<id>]`.
- asyncio copies the context into every asyncio task it creates, so the steps of a plan, which run as their own asyncio tasks, name the same task, and so do the retry and the call-limit code, which know nothing about tasks.
- Alternative: pass the task id down to every function that logs. Rejected: the retry code and the provider wrapper would take a parameter they use for nothing else.
- Alternative: JSON lines. Rejected for this size: the reader of this log is a person with `docker compose logs`. A log pipeline would want JSON, and only the formatter in the one setup function would change.

**Four levels, each with one meaning.** `INFO`: the normal course of a task. `WARNING`: something failed and the service coped (a call sent again, a failed or skipped step, a plan sent back to the planner, a failed task). `ERROR` with a traceback: an error the code did not expect, which is a bug or a broken dependency. `DEBUG`: every LLM call and every status change.
- A failed task is a warning and not an error: the service did what it is built to do with a failure. `ERROR` is kept for what somebody has to look at.

**The start and the end of a stage are logged by a decorator; everything else by a plain line.** `@traced("Planning")` writes "Planning started" and "Planning finished in N ms", or what stopped it. The three stages get identical lines from one place.
- A line that needs a value from inside the function, such as the number of steps of a plan, is written there. A decorator that logged arguments and return values would put goals and outputs into the log.

**What is never logged:** the API key, the database URL, the text of a goal, a prompt, a step's output and the result. Lines carry ids, counts, statuses, times and token numbers; of a goal only its length.
- The reasons of failures are logged: they are the sentences a client reads on the task anyway, and the provider removes the API key from an error message before it leaves the adapter.
- Tested through the API: `test_the_log_holds_no_text_of_a_task_and_no_api_key` in `tests/api/test_task_logs.py` runs a task with every level captured.

---

## Code Structure Rules

**`domain/` imports nothing from FastAPI, SQLAlchemy or the LLM adapter.** Plan validation and
scheduling are plain functions over plain values, so their tests run in milliseconds with no
mocks.

**Dependencies point inward.** Routes call services; services call domain, repositories and
adapters. Nothing in `domain/` calls outward.

---

## Data Model Decisions

### Task status is a text column with a check constraint

**Chosen:** The status is a `StrEnum` in the code and a plain text column in the database. A
check constraint on the table allows only the listed values.

**Alternative considered:** A native PostgreSQL enum type.

**Why:** Both make the database reject an unknown status. The difference is the cost of
change. A native enum needs an `ALTER TYPE` migration for each new value, which Alembic does
not generate, and removing or renaming a value is awkward. The status list is likely to grow
as execution and failure handling are built, so the option that changes with an ordinary
migration wins.

**Cost:** The allowed values are not visible as a type in the database schema, only as a
constraint, and the column takes slightly more space than an enum.

### PostgreSQL with the asyncpg driver

**Chosen:** PostgreSQL 17, reached through SQLAlchemy's async engine and `asyncpg`.

**Alternative considered:** MariaDB with `asyncmy`.

**Why:**
- The task constraints, the dependencies of a step, the parallel groups and the agent outputs are JSON. PostgreSQL has a real `JSONB` type; in MariaDB, `JSON` is text with a validity check.
- `asyncpg` is the standard async driver for SQLAlchemy and is far more widely used than `asyncmy`.
- The path to durable execution is well known on PostgreSQL: a job table read with `FOR UPDATE SKIP LOCKED`.

**Cost:** none that matters for this project.

### The steps of a plan are rows, not JSON on the plan

**Chosen:** A plan row holds the task it belongs to, the parallel groups and its creation time. Each step is a row in its own table, keyed by the plan and the step's id (such as `step_1`), with its place in the plan, agent, action, input, dependencies and status.

**Alternative considered:** The steps as one JSON value on the plan row, as the assignment's data model lists ("Steps (JSON)").

**Why:** During execution each step changes on its own: its status, then its output, tokens and timings. With rows, a step is updated without rewriting the others, two steps that finish at the same moment do not overwrite each other, and the database checks the status values. With one JSON value, every change rewrites the whole plan.

**Cost:** This deviates from the assignment's data model, and reading a plan is two queries.

### LLM calls that are not a step are rows in `llm_calls`

**Chosen:** One row per LLM call that is not a step of the plan: the task, the role (`planner`, `synthesizer` or `summarizer`), the input tokens, the output tokens, the duration and the time of the call. A step keeps its own numbers in its own columns.

**Alternative considered:** Token counters on the task row.

**Why:** The number of these calls is not fixed: the planner can be asked three times, and the synthesizer up to three times. A counter that only adds up loses which call cost what. A planner call whose plan was rejected is still counted here, though the plan itself is not kept.

**Cost:** The totals of a task are two sums, over its steps and over this table.

### The final result has its own table

**Chosen:** `task_results`, one row per completed task: the content, the provenance, the conflicts and the word count. The format is not stored again; it is the task's `output_format`.

**Alternative considered:** Columns on the task row.

**Why:** The task row is read on every `GET /tasks/{id}`, and the content can be long. It is needed only by `GET /tasks/{id}/result`.

**Cost:** One more table and one more query for the result.

### Agents are registered in code, with no `Agent` table

**Chosen:** One `Agent` class and one definition per agent (name, the actions it offers, its system prompt), held in a registry in code. The registry serves `GET /agents`, the planner prompt and plan validation.

**Alternative considered:** An `Agent` table, as the assignment's data model lists.

**Why:** The agents differ only in their prompt and their actions, and both are code. A table of four rows mirroring code constants adds a migration and a second place for the list to drift.

**Cost:** This deviates from the assignment's data model, and agents cannot be added or changed without a deploy.

**The four agents and their actions:** research (`search`, `summarize`), writing (`compose`, `edit`, `format`), analysis (`analyze`, `compare`, `identify_patterns`), code (`generate`, `explain`, `debug`).

**Agent status in `GET /agents`:** `available` when an API key is set, `unavailable` when it is empty. Every agent uses the same key, so there is no health check per agent.

### The research agent answers from the model's knowledge

**Chosen:** No web search. The research agent answers from what the model knows, and its prompt tells it to name a source only when it is confident the source exists, and never to invent one.

**Alternative considered:** Real web search, through Claude's web search tool.

**Why:** Web search adds a tool loop to the provider, makes a step's cost and time unpredictable, and cannot be reproduced with the fake provider. The assignment is about orchestration, and the agent interface allows search to be added later inside this one agent.

**Cost:** The research can be out of date, and a source it names is not verified. `sources` is the model's own claim.
