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

Submit a task as in the example above, then read it as often as you like while it runs:

    curl -s http://localhost:8000/tasks/<task_id>

- `status`: `pending`, `planning`, `executing`, then `completed`, `failed` or `cancelled`.
  A failed task has the reason in `error`.
- `progress`: `total_steps`, `completed_steps` and `current_step`. Several steps can run at
  once; `plan.steps` shows the status of each.
- `execution_trace`: one entry per step that has ended, with its agent, output, tokens and
  time.

When the task has ended, read the final result:

    curl -s http://localhost:8000/tasks/<task_id>/result

To stop a task:

    curl -s -X POST http://localhost:8000/tasks/<task_id>/cancel

To follow it in the log, where every line about a task carries its id:

    docker compose logs -f api

Deadlines, partial results, cancelling and restarts are described in
[docs/api-behaviour.md](docs/api-behaviour.md).
