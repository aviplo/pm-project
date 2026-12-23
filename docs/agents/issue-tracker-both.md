# Issue tracker: Local Markdown, mirrored to ClickUp

Markdown files are the source of truth. ClickUp is a mirror that the user watches. Everything in `issue-tracker-local.md` applies; this file adds the mirroring.

## Rules

- **Write the file first, then mirror.** Every create, status change and comment happens in the markdown file, and is then sent to ClickUp.
- **A ClickUp failure never blocks work.** The file change stands, the failure is appended to `.scratch/<feature-slug>/sync-failures.md`, and you carry on. Mention the failure in your next reply.
- **Never read ClickUp back into a file** unless the user asks for a pull in those words. If the user changed something in ClickUp, they will tell you.
- All ClickUp access goes through `clickup.sh` and `.claude/scripts/cu_tickets.py`. Never use the ClickUp MCP server.

## Operations

- **Publish tickets**: write the files, then run `.claude/scripts/cu_tickets.py push --root <clickup-id> .scratch/<feature-slug>/issues/[0-9]*.md`. `--root` is the ClickUp task that holds this feature; ask the user for it if you were not given one. The script creates parents before children and writes a `**ClickUp:** <id> <url>` line into each file.
- **Change status**: edit the `Status:` line, then run `cu_tickets.py push --root <clickup-id> <file>`. It maps the local status to the list's status.
- **Comment**: `.claude/scripts/cu_tickets.py note <file> --file <comment-file>` (or `--text`). It appends to the file's `## Comments` section and posts the same text to ClickUp.
- **Blocking edges**: write the `Blocked by:` line in the file. Mirror each edge with `cu_tickets.py block <id> --by <other-id>`, using the ids from the two files' `ClickUp:` lines.
- **Roll up parents**: containers follow their children in the files. Mirror by pushing the container's file after its status changes.
- **Resync**: run the publish command again on every ticket file. Files that already have a `ClickUp:` line are updated, the rest are created. Then delete the resolved lines from `sync-failures.md`.
- **Close**: set `Status: reviewed` in the file and push it; ClickUp shows `ai review`. The user sets `complete` in ClickUp and tells you, and only then is the file set to `closed`.

## Status mapping

| File status | ClickUp status |
| --- | --- |
| `ready-for-agent`, `open` | `to do` |
| `in-progress` | `in progress` |
| `in-review` | `in progress` |
| `blocked` | `stuck` |
| `merged` | `in progress` |
| `reviewed` | `ai review` |
| `closed` | not sent; the user sets `complete` |

## When a skill says "publish to the issue tracker"

Create the file, then mirror it with the publish command.

## When a skill says "fetch the relevant ticket"

Read the file. Do not fetch from ClickUp.
