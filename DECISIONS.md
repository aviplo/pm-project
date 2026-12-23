# Design Decisions (draft)

Draft from the design discussion on 23 Dec 2026. Items marked **Open** were proposed but not yet confirmed. Rewrite each section in your own words before submitting.

## 0. Overall architecture

**Approach chosen:** Plan-and-execute (also called orchestrator-workers). The LLM plans once, and the code executes the plan.

**Why:**
- The whole plan is visible before any agent runs, so it can be validated.
- Dependencies are known up front, so independent steps can run in parallel.
- Cost is predictable and the execution trace is a clear list of steps.

**Trade-off:** The plan is frozen. If a step discovers something unexpected, nobody changes direction. A ReAct-style agent reacts to every result, but it runs step by step, its cost is hard to cap, and it can loop.

**Middle ground (with more time):** ask the planner for a new plan when a step fails.

---

## 1. Task Decomposition Strategy

**Approach chosen:** One LLM call to a planner that returns the full plan.

**Planner input:** the task (goal plus constraints) and the list of agents that actually exist.

**Planner output:** a list of steps. Each step has an agent, an input (what exactly the agent should do), and its dependencies.

**Planner prompt:** the real agent list, a short set of rules, and one complete example plan. The output is a fixed structure, not free text.

**Validation (in code, before anything runs):**
1. Every agent named in the plan exists.
2. Every dependency points to a step that is in the plan.
3. There is no cycle.
4. No orphan step: every step's output is used by another step or by the final output.
5. The number of steps is under a fixed limit.

**When validation fails:** the plan goes back to the planner together with the list of errors. Two retries at most. If it is still invalid, the task is marked failed and no agent runs.

**Known limitation:** a dependency the planner forgot cannot be detected in code, because that is a matter of meaning. The prompt rules, the example, and the orphan check only reduce the risk.

**With more time:** a second LLM call that reviews and criticizes the plan.

---

## 2. Dependency Management

**Approach chosen:** A dependency means two things: order, and passing data.

**Execution ordering:** a step starts only after all its dependencies have completed. A step never waits for the steps that come after it.

**Data passing:** the outputs of a step's dependencies go into that step's prompt. A step that no other step depends on passes its output straight to the synthesizer.

**Cycle detection:** topological sort in rounds.
- Keep one set of steps already marked as done. It starts empty.
- Each round, a step is free if all its dependencies are in the set. Add all free steps to the set.
- A round that adds nobody while steps remain outside means there is a cycle.
- When the set contains every step, the plan is valid.

This runs on paper before execution, so no LLM call is spent on a broken plan.

---

## 3. Parallel Execution

**Approach chosen:** Steps whose dependencies are all complete run together.

**Parallel groups:** computed in code from the dependencies, not taken from the planner. The rounds of the topological sort are the parallel groups (in the assignment example: steps 1, 2, 4, then 3, then 5).

**Why async:** almost all the time is spent waiting, for Claude and for the database, and there is no heavy computation. `await` pauses only the current function, and the server keeps handling other requests. Steps run together with `asyncio.gather`.

**Concurrency limit:** 5 simultaneous LLM calls, enforced with one `asyncio.Semaphore`. The number is a setting, not a constant in the code.
- The limit exists because Claude has rate limits per API key (requests and tokens per minute). Going over returns 429 errors, and retries make it worse.
- The semaphore is one for the whole system, not one per task, because the API key is shared by all tasks.
- A normal plan has 5 to 8 steps with 3 or 4 running together, so 5 does not slow a single task down.

**Error handling:** when one parallel step fails, the steps already running are left to finish.
- The money for those calls is already spent, so we keep their output.
- Their outputs are saved, so a retry runs only the failed step and not the whole group.
- Each step catches its own error and returns a result with status `failed`. It never raises. By default `asyncio.gather` raises the first error and the other results are lost, and this avoids that.
- The only case where a running step is interrupted is when the user cancels the task.

---

## 4. Failure Recovery

**Approach chosen:** Retry, then skip the dependents, then decide between a partial result and failure.

**Retry logic:** a limited number of attempts per step, and the policy depends on the type of error. Not every error is retried.

| Error | What we do |
| --- | --- |
| Output breaks a content rule (for example empty content), or is cut off by the output limit | Send it back to Claude with the validation error. More attempts than for other errors. |
| Rate limit (429), server error (5xx), timeout, connection error | Retry with backoff. |
| Bad request or authentication error (400, 401) | No retry. It will not fix itself. |
| Claude declines the request (a refusal) | No retry. The step fails with a clear message. |
| Claude itself is down | Retry with longer intervals between attempts than for other errors, because an outage needs time to pass. No fallback to another LLM provider. If it is still down after the attempts, the step fails. |

**Who retries:** only our own failure policy. The Claude SDK retries rate limits, server errors and timeouts twice by default, and that is switched off.
- Silent SDK retries would not appear in the execution trace and could not be tested with the fake provider.
- Left on, they would multiply with our own retries.
- The provider translates each SDK error into one of our typed errors, and the policy decides from the type.

**Which typed error each failure becomes:** the provider names a failure by what the policy can do about it, not by its HTTP status alone.
- Rate limited: 429. Overloaded: 529, which is the "Claude itself is down" row of the table and gets the longer intervals. Unavailable: any other 5xx, a failed connection, and 409 (a lock timeout on Claude's side). Timed out: our own deadline, an SDK timeout and 408. Call rejected: any other 4xx. The error is named "call rejected" and not "bad request" because it also covers the two exceptions below, which are not bad requests.
- Two exceptions to the status: a spending limit arrives as 429 but is a rejected call, because waiting does not lift it; and when the API marks a response as not worth retrying (the `x-should-retry: false` header), it is a rejected call whatever its status.
- Alternative: one "unavailable" error for every 5xx. Rejected because the policy could not then give an overload its longer intervals.

**How the Claude provider is tested:** its two pure functions, the one that reads a response and the one that names a failure, have tests that build responses and errors the way the SDK builds them, with no network. The call itself is checked by one manual run with a real key.
- Alternative, the first choice: no automated test, checked by hand only. The manual run reached only the path of a normal answer; the review found defects in every other path (a rescued refusal read as invalid, a spending limit retried as a rate limit, a context-window cut-off read as invalid).
- Alternative: tests against a fake HTTP transport. Rejected because they tie the tests to the SDK's HTTP layer.
- Cost: the tests use SDK types to build their inputs, so an SDK upgrade can require changing them.

**Output guardrail:** every LLM response is validated with a Pydantic model before it is used, both the planner's plan and each agent's output. A response that fails validation is never passed to the next step.
- The structure itself is enforced by Claude's native structured output: the model is constrained to the schema, so invalid JSON almost never happens.
- Alternative: ask for JSON in the prompt and parse the text. It needs a repair loop for malformed output, which native structured output makes unnecessary.
- The Pydantic model still checks what a schema cannot express, such as content that is empty.
- A response that fails this check raises its own typed error, invalid answer, separate from the error for a response cut off by the output limit. The failure policy treats it as the first row of the table above: the response goes back to Claude with the validation error.

**How the provider asks for structured output:** it sends the JSON schema of the expected answer with the request (`output_config`), reads the stop reason of the response, and only then validates the text with the Pydantic model.
- Order of the checks: refused first, then cut off by the output limit, then validation.
- Alternative: the SDK helper `messages.parse`, which takes the Pydantic model and returns the parsed object. This was the first choice. It validates the JSON inside the call, before our code can read the stop reason, so an answer cut off by the output limit would be reported as an invalid answer and never as cut off. A refused answer has the same problem. The execution trace would then name the wrong cause, and the failure policy, which decides by error type, could not tell the cases apart.
- It is still native structured output, with the same guarantee: the model is constrained to the schema either way.
- Cost: a few more lines in the provider, which builds the schema and validates the text itself.

**Refusals:** Claude can decline a request; this arrives as a normal response, not as an error. The request opts in to the API's server-side fallback, which re-runs a declined request on another Claude model inside the same call. If that also declines, the step fails and is not retried.
- This is not a fallback to another LLM provider (see the table above); it stays within Claude.
- Cost: the fallback is a beta feature of the API.

**Step statuses:** two separate enums.
- `TaskStatus`, exactly as in the assignment: pending, planning, executing, completed, failed, cancelled.
- `StepStatus`, defined by us: pending, running, completed, failed, skipped.
- `failed` means the step ran and fell. `skipped` means it never ran because a step it depends on failed, and it cost nothing. The trace shows the reason.
- They are separate because a step is never in `planning` and a task is never `skipped`.

**After the final failure of a step:**
- Every step that depends on it, directly or through other steps, never starts and is marked `skipped`.
- Steps that are not connected to it continue.
- The system does not know which step is "important". It only knows the dependencies.

**Partial results:**
- If the final step can no longer run, the task is marked failed, with the step that failed, and the outputs that did complete are kept.
- If only a side step failed, the task continues and returns a partial result.

**Failure response to the client:**
- `status: failed` and a clear system error message are always written on the task record. The client reads them from `GET /tasks/{id}`.
- The client gets an LLM-written explanation in natural language.
- The system message is the fallback in two cases: Claude is down, or there is not enough time to wait for an answer.
- A planning failure does not go through the synthesizer, which only combines agent outputs.

**A call that never returns:** every LLM call has a timeout, 120 seconds by default and a setting. When it passes, the call is cut and treated as a normal step failure, with a retry.

**Server crash during execution:**
- Running steps live in the server's memory, so a crash loses them. The task would stay in `executing` forever.
- What survives is what was already saved: the output of every completed step.
- Recovery runs once at startup, in the FastAPI `lifespan`, before the first request. Docker restarts the server, so the startup itself is the trigger and no sweeper is needed.
- The server finds tasks stuck in `planning` or `executing` by task_id, loads the plan and its steps, and resumes. Completed steps keep their saved output. A step that was running goes back to `pending` and runs again, with the saved outputs of its dependencies.
- Build order: first mark stuck tasks as failed with the reason "server restarted" (about ten lines, and safe), then add the automatic resume once everything else works.

**Why no Redis queue:** with one server, the database plus startup recovery gives the same result as a queue.

**Known limitation:** this breaks with more than one server. A step marked `executing` looks the same whether its server died or another live server is running it right now, so a restarting server could run it a second time. The fix is to record who holds each step and when it last gave a sign of life (in the database, or with a durable queue where this comes ready-made).

---

## 5. Context Management

**What each agent receives:**
1. Its own system prompt.
2. Its instruction (the step input).
3. The outputs of the steps it depends on. Not "whoever ran before it".
4. The task constraints (word limit, tone, format).

**What it does not receive:** outputs of steps it does not depend on. For example, the writing step gets the comparison and the code examples, not the raw research.

**Token limits:** an output that is too long is summarized before it is passed on.

**Model:** one setting for every role (planner, agents, synthesizer), with `claude-opus-5-5` as the default. It is changed in the environment, not in the code.
- Alternative: a stronger model for the planner and a cheaper one for the agents. That is a real saving, but a second setting and a second thing to tune; the provider interface allows it later without changes.

**Output limit:** one setting, 16,000 tokens by default, that cannot be set above 21,000.
- The limit includes the model's reasoning, not only the text of the answer.
- Why the upper bound: the Claude API accepts a larger limit only for a streamed call, and the service does not stream. Above the bound the SDK refuses the call before sending it, so a bad value is rejected when the settings load.
- Alternative: stream every call. It lifts the bound, but it is more code in the provider for a limit the service is not near.

**What the model writes and what the code measures:** the model returns only `content`, `sources` and `confidence`. The code adds the step id, the agent name, the status, the tokens used and the execution time.
- `execution_time_ms` is the time the LLM call itself took. The provider measures it around its own call, so the time a step waited for a free slot under the concurrency limit is not counted. Alternative: wall time including the wait; rejected because the number would then change with the load of the system and not with the step.
- `confidence` is the model's own estimate against a short rubric in the prompt. It is weak evidence and is not used to make decisions.

---

## 6. One Thing I Would Do Differently With More Time

Candidates so far:
- Re-planning when a step fails.
- An LLM critic pass over the plan.
- Support for several servers: step ownership with a heartbeat, or a durable queue with separate workers, so the API can fall while the work continues.

---

## 7. Task Submission and Storage

Decided on 23 Dec 2026 for the first build stage.

**Submit response:** `POST /tasks` returns `202 Accepted` with the task id and its status.
- 202 says "stored, the work happens later", which stays true in every stage.
- The status is `pending` until the planner exists, then `planning` as in the assignment's example.

**Task id:** a UUIDv7 generated by the application.
- A malformed id is rejected with 422 before any query runs. A well-formed id that does not exist returns 404.
- Alternative: an auto-increment integer, which lets anyone enumerate tasks.

**Input validation:**
- `goal` is required, with a maximum length.
- The three constraints from the assignment are typed (`max_words`, `tone`, `include_code_examples`). Unknown constraint keys are accepted and stored, because the assignment defines constraints as open JSON.
- `output_format` is a closed list (`markdown`, `text`), so the synthesizer never receives a format it cannot produce.
- No `deadline` field yet. A field that nothing honours would be a silent lie in the API. It is tracked as an optional ticket.

**Read response:** `GET /tasks/{id}` returns only fields that are true today. `progress` and `execution_trace` are added in the stage that produces them, not returned as zeros and an empty list.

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
- The plan steps, step inputs and agent outputs are JSON. PostgreSQL has a real `JSONB` type; in MariaDB, `JSON` is text with a validity check.
- `asyncpg` is the standard async driver for SQLAlchemy and is far more widely used than `asyncmy`.
- The path to durable execution is well known on PostgreSQL: a job table read with `FOR UPDATE SKIP LOCKED`.

**Cost:** none that matters for this project.

### Agents are registered in code, with no `Agent` table

**Chosen:** One `Agent` class and one definition per agent (name, the actions it offers, its system prompt), held in a registry in code. The registry serves `GET /agents`, the planner prompt and plan validation.

**Alternative considered:** An `Agent` table, as the assignment's data model lists.

**Why:** The agents differ only in their prompt and their actions, and both are code. A table of four rows mirroring code constants adds a migration and a second place for the list to drift.

**Cost:** This deviates from the assignment's data model, and agents cannot be added or changed without a deploy.

---

## Still open

- Research agent: LLM only, or real web search.
- Retry counts per error type, and the backoff.
- Failure cases raised but not yet decided:
  - Response cut off because it hit the output token limit.
  - Input too long for the model (too much context from dependencies).
  - Valid structure but bad content: empty output, or constraints ignored (for example the word limit).
  - The synthesizer fails after all steps succeeded.
  - The database is unavailable when saving a step's output.
  - An unexpected bug in our own code during a step.
  - The whole task takes too long (overall deadline).
