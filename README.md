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
