# Choosing the tracker mode

Skills read one file: `docs/agents/issue-tracker.md`. To switch mode, copy one of these over it:

- `issue-tracker-local.md`: markdown tickets only
- `issue-tracker-clickup.md`: ClickUp only, over the REST API
- `issue-tracker-both.md`: markdown is the source of truth, mirrored to ClickUp

The ClickUp modes need `clickup.sh` on `PATH`, the token file it reads, and `.claude/clickup.json` filled in for this project. `candidates.py`, `claim.py`, `rollup.py` and `cu.py` must also be on `PATH` for the ClickUp-only mode.
