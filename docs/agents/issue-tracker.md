# Issue tracker: Local Markdown

Tickets and specs for this repo live as markdown files in `.scratch/`. Nothing is sent anywhere else.

## Conventions

- One feature per directory: `.scratch/<feature-slug>/`. The spec is `spec.md`.
- One file per ticket, containers included, in one flat folder: `.scratch/<feature-slug>/issues/<ID>-<slug>.md`.
- The ID is the ticket's position in the tree, two digits per level joined by dots: `01`, `01.02`, `01.02.03`, to any depth. `issues/TREE.md` shows the whole tree.
- Each file records `Type`, `Kind` (leaf or container), `Parent`, `Children`, `Blocked by` and `Status` near the top.
- **Status values**, in order: `ready-for-agent` (leaf) or `open` (container), `in-progress`, `in-review`, `blocked`, `merged`, `reviewed`, `closed`.
- **Change status**: edit the `Status:` line.
- **Comment**: append under a `## Comments` heading at the bottom of the file, with a dated sub-heading.
- **Blocking edges**: the `Blocked by:` line lists ticket IDs. A ticket is unblocked when every listed ticket, and every blocker of every container above it, is `closed`.
- **Close**: set `Status: closed`.

## When a skill says "publish to the issue tracker"

Create the file under `.scratch/<feature-slug>/issues/` (creating the directory if needed). Publish parents before children.

## When a skill says "fetch the relevant ticket"

Read the file at the referenced path or with the referenced ID.
