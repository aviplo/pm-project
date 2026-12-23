# Issue tracker: ClickUp (REST API)

Tickets for this repo live in ClickUp. All access goes through `clickup.sh` (on `PATH`) and the scripts in `.claude/scripts/`. Never use the ClickUp MCP server. Project ids, the assignee, protected tasks and the stage-to-status map are in `.claude/clickup.json`.

## Conventions

- **One list holds everything.** The hierarchy is built from parent tasks, not folders or lists. Every ticket is created with a `parent`.
- **Tree levels**: an epic is a child of the feature's root task, a task is a child of an epic, a subtask is a child of a task, and so on. Publish parents before children. If ClickUp refuses a level because of its nesting limit, create the ticket under the deepest parent it accepts, put the full path in the name (`1.2.3.1 ...`), and tell the user which levels were flattened.
- **Ticket kind is a tag**: `epic`, `task` or `bug`. Never a custom task type.
- **Create a ticket**: `.claude/scripts/cu_tickets.py create --name "<ID> <title>" --parent <clickup-id> --kind <epic|task|bug> --body-file <file>`. It sets the assignee and the `to do` status.
- **Read a ticket**: `.claude/scripts/cu_tickets.py get <id>` (description as markdown, with subtasks). Comments: `clickup.sh GET /task/<id>/comment`.
- **Find work**: `candidates.py [--ids ID ...]` lists open leaf tickets under this repo's root, deepest first, including orphaned claims.
- **Claim**: `claim.py --branch <branch> <id> [<id> ...]`. It sets `in progress`, posts the `[claude-claim]` comment and marks the ancestors. It refuses a ticket that has subtasks, which is correct: only leaves are built.
- **Change stage**: `.claude/scripts/cu_tickets.py stage <id> <stage>`, where stage is `ready`, `claimed`, `built`, `blocked`, `merged` or `reviewed`. The script maps the stage to this list's status.
- **Comment**: `.claude/scripts/cu_tickets.py comment <id> --file <file>` (or `--text`). Comments never notify everyone.
- **Blocking edges**: `.claude/scripts/cu_tickets.py block <id> --by <other-id>`. Also write the blockers in the ticket body under "Blocked by", so the order is readable without the dependency view.
- **Roll up parents**: `rollup.py` shows what would change; `rollup.py --apply` applies it. Run it after every stage change of a leaf.
- **Close**: an agent's last stage is `reviewed`, which sets `ai review`. Never set `complete`, `ai`, `ai plan` or `ai go`; those belong to the user.
- **Protected tasks**: the queue containers listed under `protected` in the config never change status and never roll up.
- **Commits** end with the ticket id: `(CU-<id>)`.
- Never add a `Co-Authored-By` trailer, a "Generated with Claude Code" line, or any other mention of Claude or AI to a commit message, PR or MR title or body.

## API rules

- Add assignees as a delta: `{"assignees":{"add":[<id>]}}`. Never send a bare list.
- A long body goes through stdin: `echo '<json>' | clickup.sh POST /task/<id>/comment -`.
- `clickup.sh` prints the response body and exits 1 on HTTP 400 or above. Read the body before retrying; do not retry the same call unchanged.
- Delete only tickets you created as tests.

## When a skill says "publish to the issue tracker"

Create the ticket with `cu_tickets.py create` under its parent. For a spec, create one task under the feature's root with the spec as its body.

## When a skill says "fetch the relevant ticket"

Run `.claude/scripts/cu_tickets.py get <id>`, then read its comments.
