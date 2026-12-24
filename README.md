# Agent Orchestration Platform

A service that receives a task, has a planner break it into steps, routes each step to a
specialised agent, runs the steps in dependency order (in parallel where possible) and
synthesises one result with a trace of who produced what.

## How to run the project

You need Docker with the compose plugin.

    cp .env.example .env
    docker compose up --build

The API listens on http://localhost:8000 and the interactive API docs are at
http://localhost:8000/docs. Check that it is up:

    curl http://localhost:8000/health

Set `ANTHROPIC_API_KEY` in `.env` to make real LLM calls.

## How to run tests

You need [uv](https://docs.astral.sh/uv/). From the repository root:

    make install    # create the environment
    make test       # run the tests
    make check      # lint, type check and tests

## How to track execution progress

Submit a task and keep its id:

    curl -s -X POST http://localhost:8000/tasks \
      -H 'content-type: application/json' \
      -d '{"goal": "Write a comparison blog post about Python vs JavaScript for beginners",
           "constraints": {"max_words": 1500, "tone": "friendly"}}'

Then read the task as often as you like while it runs:

    curl -s http://localhost:8000/tasks/<task_id>

The answer shows where the task stands:

- `status`: `pending`, `planning`, `executing`, then `completed` or `failed`. A failed task
  has the reason in `error`.
- `plan`: the steps with the status of each, and the groups of steps that can run together.
  It is `null` until the planner has produced a valid plan.
- `progress`: `total_steps`, `completed_steps` and `current_step`. Several steps can run at
  once; `current_step` is the first running step in the plan's order, and every running
  step is visible in `plan.steps`.
- `execution_trace`: one entry per step that has finished, in the order the steps finished,
  with the agent, its output, the tokens it used and the time its calls took. `attempts` is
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
text with its word count and which step contributed what. A failed task keeps the outputs
of the steps that completed in the trace, and has the reason in `error`. `total_tokens`
covers every LLM call
of the task, the planner and the synthesizer included, so it is larger than the sum of
`tokens_used` over the trace, which holds the steps only.

A task in which a step failed can still complete, with a partial result. The result is
written from the final steps, the steps no other step depends on. When at least one of
them completed, the task ends as `completed` with `error: null`, and `result` says what is
missing:

- `partial`: `true` when a step failed or was skipped, `false` for a full result.
- `missing_steps`: the ids of the failed and skipped steps, in the plan's order; an empty
  list for a full result. The reason of each is in its entry of `execution_trace`.

Both keys are in every result, so a client checks `result.partial` and needs no other
rule. When no final step completed, the task ends as `failed` and `result` stays `null`.
