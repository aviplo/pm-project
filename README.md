# Agent Orchestration Platform

A service that receives a task, has a planner break it into steps, routes each step to a
specialised agent, runs the steps in dependency order (in parallel where possible) and
synthesises one result with a trace of who produced what.

## How to run the project

You need Docker with the compose plugin, and a key for the Claude API.

    cp .env.example .env

Set `ANTHROPIC_API_KEY` in `.env`. Without a key the service still starts, but every task
fails at planning with an `error` that says the key is missing. Then start it:

    docker compose up --build

The API listens on http://localhost:8000. The interactive API docs are at
http://localhost:8000/docs: they list every endpoint with its responses and status codes,
and the assignment's example task can be sent from there as it is. Check that the service
is up:

    curl http://localhost:8000/health

## How to run tests

You need [uv](https://docs.astral.sh/uv/) and a running Docker: the tests start their own
throwaway PostgreSQL container. They make no real LLM calls and need no API key. From the
repository root:

    make install    # create the environment
    make test       # run the tests
    make check      # lint, type check and tests

## Available agents and their capabilities

    curl -s http://localhost:8000/agents

| Agent | Capabilities |
| --- | --- |
| `research` | `search`, `summarize` |
| `writing` | `compose`, `edit`, `format` |
| `analysis` | `analyze`, `compare`, `identify_patterns` |
| `code` | `generate`, `explain`, `debug` |

A capability is an action a plan step can ask of that agent. The planner is given this
list, and a plan that names an agent or an action that is not in it is rejected. Each agent
is one LLM call with its own system prompt; none of them browses the web or runs code.
`status` is `available` when `ANTHROPIC_API_KEY` is set and `unavailable` when it is empty.

## Example task and resulting plan

A task that uses all four agents:

    curl -s -X POST http://localhost:8000/tasks \
      -H 'content-type: application/json' \
      -d '{"goal": "Compare PostgreSQL and MongoDB for a small e-commerce backend, and recommend one",
           "constraints": {"max_words": 500, "tone": "practical", "include_code_examples": true},
           "output_format": "markdown"}'

The answer has the `task_id` to read the task with. This is the plan the planner wrote for
it in a real run, with the instructions shortened:

| Step | Agent | Action | Instruction (`input`) | Depends on |
| --- | --- | --- | --- | --- |
| `step_1` | `research` | `search` | Find the strengths and weaknesses of PostgreSQL for a small e-commerce backend | none |
| `step_2` | `research` | `search` | Find the strengths and weaknesses of MongoDB for a small e-commerce backend | none |
| `step_3` | `analysis` | `compare` | Compare the two using the research findings, and recommend one | `step_1`, `step_2` |
| `step_4` | `code` | `generate` | Write the same checkout transaction in PostgreSQL and in MongoDB | none |
| `step_5` | `writing` | `compose` | Write the comparison and the recommendation, with the code examples | `step_3`, `step_4` |

The service computes from the dependencies which steps can run together:

    "parallel_groups": [["step_1", "step_2", "step_4"], ["step_3"], ["step_5"]]

The groups show the earliest point at which a step can start. A step does not wait for a
whole group: `step_3` starts as soon as `step_1` and `step_2` are done, even while `step_4`
is still running.

That run completed all five steps in 145 seconds, used 37,750 tokens and returned a text of
492 words. The planner is an LLM, so another run can give a slightly different plan.

## How to track execution progress

Submit a task as in the example above and keep its `task_id`.

The body takes `goal` (required), `constraints`, `output_format` (`markdown` or `text`)
and `deadline`. `deadline` is optional and is in seconds: a whole number from 1 to 86400,
counted from the submission. This task gets ten minutes:

    curl -s -X POST http://localhost:8000/tasks \
      -H 'content-type: application/json' \
      -d '{"goal": "Explain what a DAG is", "deadline": 600}'

Any other form of `deadline`, such as a date or a number in a string, is rejected with 422
and a message that says the value is in seconds. A task sent without it, or with
`"deadline": null`, has no overall limit. A `deadline` key inside `constraints` is accepted
and not enforced: the limit is only the top-level field. The assignment's example took 229
seconds in a real run, so a deadline of a few minutes can fail it.

Then read the task as often as you like while it runs:

    curl -s http://localhost:8000/tasks/<task_id>

The answer shows where the task stands:

- `status`: `pending`, `planning`, `executing`, then `completed`, `failed` or `cancelled`.
  A failed task has the reason in `error`. These three are final: they never change.
- `plan`: the steps with the status of each, and the groups of steps that can run together.
  It is `null` until the planner has produced a valid plan.
- `progress`: `total_steps`, `completed_steps` and `current_step`. Several steps can run at
  once; `current_step` is the first running step in the plan's order, and every running
  step is visible in `plan.steps`.
- `execution_trace`: one entry per step that has finished, was skipped or was cut by a
  cancel, a restart or the task's deadline, in the order the steps ended, with
  the agent, its output, the tokens it used and the time its calls took. `attempts` is
  the number of LLM calls the step made: it is more than 1 when a call failed with an error
  that can pass by itself (a rate limit, a server error, a timeout, an overload) and was
  sent again. The tokens and the time are the sums over all attempts. The entry of a failed
  step has no output and an `error` with the reason of its last attempt.
- When a step fails, the steps built on it, directly or through other steps, never run:
  their status is `skipped`, and each has a trace entry with no output, zero tokens, time
  and attempts, and an `error` that names the failed step. The steps that are not built on
  the failed step still run. `completed_steps` counts neither failed nor skipped steps.

The result is read at its own address, for a task in any status:

    curl -s http://localhost:8000/tasks/<task_id>/result

It returns the same `execution_trace`, the token totals and, once the task has ended, the
total time. `result` is `null` until the status is `completed`; then it holds the final
text with its word count and which step contributed what. A failed or cancelled task keeps
the outputs of the steps that completed in the trace; a failed task has the reason in
`error`. `total_tokens` covers every LLM call of the task, the planner, the synthesizer and
the summaries included, so it is larger than the sum of `tokens_used` over the trace, which
holds the steps only.

A step that depends on an output longer than 20,000 characters receives a summary of it,
written by one extra LLM call. When that call fails for good, the step fails with
`attempts: 0`, because its own call was never sent. The trace and the result always use the
full output.

A task in which a step failed can still complete, with a partial result. The result is
written from the final steps, the steps no other step depends on. When at least one of
them completed, the task ends as `completed` with `error: null`, and `result` says what is
missing:

- `partial`: `true` when a step failed or was skipped, `false` for a full result.
- `missing_steps`: the ids of the failed and skipped steps, in the plan's order; an empty
  list for a full result. The reason of each is in its entry of `execution_trace`.

Both keys are in every result, so a client checks `result.partial` and needs no other
rule. When no final step completed, the task ends as `failed` and `result` stays `null`.

### Following a task in the log

    docker compose logs -f api

Every line the service writes for a task carries its id as `[task=<task_id>]`: the
submission, each stage with its time, each step with its attempts and tokens, and as a
warning every LLM call that failed, every failed or skipped step and a failed task with
its reason. Start the stack with `LOG_LEVEL=DEBUG docker compose up` to also see every LLM
call and every status change. The log never holds the text of a goal, a prompt or an output.

### When a task runs out of time

`GET /tasks/<task_id>` shows `deadline_at`, the time the task's deadline ends, or `null`
for a task sent without one. The deadline covers the whole task: planning, every step, the
waits and the writing of the result. A task that has not finished by then reads:

- `status`: `failed`, with `error`: "The task did not finish before its deadline."
- A step that was running is `cancelled`: its trace entry has no output, and `error` says
  "The task ran out of time before this step finished." Its call is cut at once. Steps
  that had not started stay `pending`.
- The outputs of the steps that completed stay readable in the trace. `result` is `null`:
  no partial result is written, because writing one would take a further call after the
  deadline.
- `total_tokens` of a task that ran out of time is a lower bound. A call that was cut
  reports no tokens, although the provider may bill for it.

### Cancelling a task

    curl -s -X POST http://localhost:8000/tasks/<task_id>/cancel

Cancel works in every status that is not final. The request cuts the LLM calls that are
running, waits until the work has stopped, and only then answers with status 200:

    {"task_id": "...", "status": "cancelled", "completed_steps": [...]}

- `completed_steps` holds the steps that completed, as trace entries with their outputs,
  in the order they finished. It is empty when the task was still being planned.
- A step that was running becomes `cancelled`: its trace entry has no output, and `error`
  says "The task was cancelled before this step finished." Steps that had not started stay
  `pending`.
- A cancelled task has `result: null` and `error: null`. No partial result is written: the
  client asked to stop, so no further call is made.
- `total_tokens` of a cancelled task is a lower bound. A call that was cut reports no
  tokens, although the provider may bill for it.
- Cancelling a cancelled task again answers 200 with the same body. An unknown task
  answers 404. A task that is `completed` or `failed` answers 409 with a sentence that
  names its status, and is not changed.

### When the server restarts

The work on a task runs inside the API server. A restart therefore cuts off every task
that has not ended: when the server starts again, each of them becomes `failed` with "The
server restarted while the task was running.", and its running steps become `cancelled`
with "The server restarted before this step finished." The outputs of the steps that
completed stay readable in the trace. Under `docker compose watch`, a code edit restarts
the server and so fails every running task.
