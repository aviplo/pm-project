# API behaviour in detail

What a client of the service can rely on, beyond the short version in the
[README](../README.md#how-to-track-execution-progress).

## Submitting a task: `POST /tasks`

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

## Reading a task: `GET /tasks/<task_id>`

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

## Reading the result: `GET /tasks/<task_id>/result`

The result can be read for a task in any status.

It returns the same `execution_trace`, the token totals and, once the task has ended, the
total time. `result` is `null` until the status is `completed`; then it holds the final
text with its word count and which step contributed what. A failed or cancelled task keeps
the outputs of the steps that completed in the trace; a failed task has the reason in
`error`. `total_tokens` covers every LLM call of the task, the planner, the synthesizer and
the summaries included, so it is larger than the sum of `tokens_used` over the trace, which
holds the steps only.

## Long outputs between steps

A step that depends on an output longer than 20,000 characters receives a summary of it,
written by one extra LLM call. When that call fails for good, the step fails with
`attempts: 0`, because its own call was never sent. The trace and the result always use the
full output.

## Partial results

A task in which a step failed can still complete, with a partial result. The result is
written from the final steps, the steps no other step depends on. When at least one of
them completed, the task ends as `completed` with `error: null`, and `result` says what is
missing:

- `partial`: `true` when a step failed or was skipped, `false` for a full result.
- `missing_steps`: the ids of the failed and skipped steps, in the plan's order; an empty
  list for a full result. The reason of each is in its entry of `execution_trace`.

Both keys are in every result, so a client checks `result.partial` and needs no other
rule. When no final step completed, the task ends as `failed` and `result` stays `null`.

## Following a task in the log

    docker compose logs -f api

Every line the service writes for a task carries its id as `[task=<task_id>]`: the
submission, each stage with its time, each step with its attempts and tokens, and as a
warning every LLM call that failed, every failed or skipped step and a failed task with
its reason. Start the stack with `LOG_LEVEL=DEBUG docker compose up` to also see every LLM
call and every status change. The log never holds the text of a goal, a prompt or an output.

## When a task runs out of time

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

## Cancelling a task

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

## When the server restarts

The work on a task runs inside the API server. A restart therefore cuts off every task
that has not ended: when the server starts again, each of them becomes `failed` with "The
server restarted while the task was running.", and its running steps become `cancelled`
with "The server restarted before this step finished." The outputs of the steps that
completed stay readable in the trace. Under `docker compose watch`, a code edit restarts
the server and so fails every running task.
