# pm-project

An agent orchestration service: a planner breaks a submitted task into steps, specialised
agents run the steps in dependency order, and a synthesizer combines their outputs into one result.

## Commands

Run from the repository root:

- Install: `make install` (uses `uv`)
- Lint: `make lint`; format: `make format`
- Type check: `make typecheck`
- Tests: `make test`
- Everything before a merge: `make check`

## Layout

The project is one Python service at the repository root. Its code lives in `app/` and is
imported as `app.…`. Tests live in `tests/` and mirror the `app/` folders.

Dependencies point inward: routes call services; services call domain, repositories and
adapters. `domain/` imports nothing from FastAPI, SQLAlchemy or the LLM adapter, and calls
nothing outward.

Create a file only when the stage being built needs it. No empty or stub files in the repo.
Where the later pieces go when their stage arrives:

- `app/dependencies.py`: the FastAPI `Depends` providers for the session, the settings and the
  task runner.
- The LLM provider is built by a function passed to `create_app`: `app/main.py` passes the one
  that builds the Claude provider, and tests pass the fake provider there (`tests/support.py`).
- `app/services/task_runner.py`: owns the in-flight asyncio tasks (task id to running task),
  which cancellation needs.
- `app/services/`: planning, execution, synthesis, and the task use cases.
- `app/domain/`: `plan.py`, `plan_validation.py`, `scheduling.py`, `step_context.py`, and
  `failure_policy.py` for the retry, skip or fail decisions.
- `app/prompts/`: `planner.py`, `synthesizer.py` and one file per agent.
- `app/agents/`: the agents and their registry. `app/adapters/llm/`: the provider interface,
  the Claude provider and the fake provider.
- `app/repositories/execution_repository.py`: one repository for plans and their steps, since
  steps are always read and written through their plan.
- The plan is defined twice, not three times: the domain model and the ORM model. The API
  returns the domain model; add `schemas/plan.py` only if the API shape really differs.
- `tests/conftest.py`: the client, test database and fake provider fixtures.
- Each of the six required tests is findable by name: split execution tests into separate
  files or name them `test_sequential_…`, `test_parallel_…`, `test_step_failure_…`.

Rules for all code are in `.claude/rules/code-quality.md`; Python rules are in
`.claude/rules/backend.md`.

## Git

- Every commit is one feature. Do not mix two features in a commit.
- Commit messages follow Conventional Commits with a scope, and the ticket id when there is one:
  `feat(billing): add usage limit check (01.02)`.
- No `Co-Authored-By` trailer and no generated-by line in commit messages or merge requests.
- Branches: work and commit directly on `main`. Do not open a feature branch unless the user asks for one.
- Never push. The user pushes.

## Agent skills

The files named here are local working files. They are gitignored, so a fresh clone does not
have them.

### Issue tracker

Tickets and specs are markdown files under `.scratch/<feature-slug>/`. See `docs/agents/issue-tracker.md`.

### Domain docs

Design decisions are recorded in `DECISIONS.md`. There is no glossary and there are no ADRs yet;
if they are added, they are one `GLOSSARY.md` and `docs/adr/` at the repo root. See
`docs/agents/domain.md`.
