#!/usr/bin/env python3
"""Ticket operations for ClickUp, on top of clickup.sh (which must be on PATH).

Used by the tracker definitions in docs/agents/. Reads .claude/clickup.json for the list,
assignee, protected tasks and the stage-to-status map. Never reads the token itself.
Every command prints JSON.

  cu_tickets.py get ID
  cu_tickets.py create --name N --parent ID --kind epic|task|bug [--body-file F] [--stage ready]
  cu_tickets.py stage ID STAGE            # STAGE is a key of "stages" in the config
  cu_tickets.py comment ID (--text T | --file F)
  cu_tickets.py block ID --by OTHER_ID    # ID waits for OTHER_ID
  cu_tickets.py push --root ID FILE [FILE ...]   # mirror markdown tickets to ClickUp
  cu_tickets.py note FILE (--text T | --file F)  # comment in the file and in ClickUp

Add --dry-run before the command name to print the calls without sending them.
"""
from __future__ import annotations

import argparse
import datetime
import json
import pathlib
import re
import subprocess
import sys

CONFIG_PATH = pathlib.Path(".claude/clickup.json")
CLICKUP_LINE = re.compile(r"^\*\*ClickUp:\*\*\s*(\S+)", re.MULTILINE)
FIELD = r"^\*\*{name}:\*\*\s*(.+)$"
TITLE = re.compile(r"^#\s*([\d.]+):\s*(.+)$", re.MULTILINE)

dry_run = False


def fail(message: str) -> None:
    print(json.dumps({"error": message}), file=sys.stderr)
    sys.exit(1)


def load_config() -> dict:
    if not CONFIG_PATH.is_file():
        fail(f"missing {CONFIG_PATH}; run from the repository root")
    return json.loads(CONFIG_PATH.read_text())


def api(method: str, path: str, body: dict | None = None) -> dict:
    """Call clickup.sh. In dry-run mode, print the call and return a placeholder."""
    if dry_run:
        print(json.dumps({"dryRun": [method, path, body]}))
        return {"id": "DRYRUN", "url": "dry-run"}
    command = ["clickup.sh", method, path]
    if body is not None:
        command.append(json.dumps(body))
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"{method} {path}: {result.stderr.strip() or result.stdout.strip()}")
    text = result.stdout.strip()
    return json.loads(text) if text else {}


def status_for(config: dict, stage: str) -> str:
    stages = config["stages"]
    if stage not in stages:
        fail(f"unknown stage '{stage}'; use one of: {', '.join(stages)}")
    status = stages[stage]
    if status in config.get("never_set", []):
        fail(f"status '{status}' is set by the user only")
    return status


def create_task(config: dict, name: str, parent: str, kind: str, body: str, stage: str) -> dict:
    payload = {
        "name": name,
        "parent": parent,
        "status": status_for(config, stage),
        "tags": [kind],
        "assignees": [config["assignee"]],
        "markdown_content": body,
    }
    task = api("POST", f"/list/{config['list_id']}/task", payload)
    return {"id": task.get("id"), "url": task.get("url")}


def set_stage(config: dict, task_id: str, stage: str) -> dict:
    if task_id in config.get("protected", []):
        fail(f"{task_id} is a protected container; its status is never changed")
    status = status_for(config, stage)
    api("PUT", f"/task/{task_id}", {"status": status})
    return {"id": task_id, "status": status}


def add_comment(task_id: str, text: str) -> dict:
    api("POST", f"/task/{task_id}/comment", {"comment_text": text, "notify_all": False})
    return {"id": task_id, "commented": True}


def field(text: str, name: str) -> str:
    match = re.search(FIELD.format(name=re.escape(name)), text, re.MULTILINE)
    return match.group(1).strip() if match else ""


def kind_for(config: dict, ticket_type: str, is_container: bool) -> str:
    if ticket_type.startswith("epic"):
        return "epic"
    return config.get("container_tag", "epic") if is_container and config.get("tag_containers_as_epic") else "task"


def log_failure(ticket_file: pathlib.Path, error: str) -> None:
    log = ticket_file.parent.parent / "sync-failures.md"
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    with log.open("a") as handle:
        handle.write(f"- {stamp} `{ticket_file.name}`: {error}\n")


def push_file(config: dict, ticket_file: pathlib.Path, root: str) -> dict:
    """Create or update the ClickUp task that mirrors one markdown ticket."""
    text = ticket_file.read_text()
    title = TITLE.search(text)
    if not title:
        raise RuntimeError("no '# <ID>: <title>' heading")
    ticket_id, name = title.group(1), title.group(2).strip()
    stage = config["local_status"].get(field(text, "Status").split(" ")[0], "ready")
    existing = CLICKUP_LINE.search(text)

    if existing:
        result = set_stage(config, existing.group(1), stage)
        api("PUT", f"/task/{existing.group(1)}", {"name": f"{ticket_id} {name}", "markdown_content": text})
        return {"file": ticket_file.name, "action": "updated", **result}

    parent_id = root
    if "." in ticket_id:
        parent_ticket = ticket_id.rsplit(".", 1)[0]
        matches = sorted(ticket_file.parent.glob(f"{parent_ticket}-*.md"))
        if not matches:
            raise RuntimeError(f"parent file for {parent_ticket} not found")
        parent_line = CLICKUP_LINE.search(matches[0].read_text())
        if not parent_line:
            raise RuntimeError(f"parent {parent_ticket} is not mirrored yet; push it first")
        parent_id = parent_line.group(1)

    is_container = field(text, "Kind").startswith("container")
    kind = kind_for(config, field(text, "Type"), is_container)
    task = create_task(config, f"{ticket_id} {name}", parent_id, kind, text, stage)
    marker = f"**ClickUp:** {task['id']} {task['url']}\n"
    lines = text.split("\n", 2)
    ticket_file.write_text(lines[0] + "\n\n" + marker + ("\n".join(lines[1:]) if len(lines) > 1 else ""))
    return {"file": ticket_file.name, "action": "created", **task}


def ticket_order(path: pathlib.Path) -> list[int]:
    return [int(part) for part in path.name.split("-", 1)[0].split(".") if part.isdigit()]


def main() -> None:
    global dry_run
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("get").add_argument("id")

    create = commands.add_parser("create")
    create.add_argument("--name", required=True)
    create.add_argument("--parent", required=True)
    create.add_argument("--kind", required=True, choices=["epic", "task", "bug"])
    create.add_argument("--body-file")
    create.add_argument("--stage", default="ready")

    stage = commands.add_parser("stage")
    stage.add_argument("id")
    stage.add_argument("stage")

    comment = commands.add_parser("comment")
    comment.add_argument("id")
    block = commands.add_parser("block")
    block.add_argument("id")
    block.add_argument("--by", required=True)
    push = commands.add_parser("push")
    push.add_argument("--root", required=True, help="ClickUp id of the task that holds this feature's epics")
    push.add_argument("files", nargs="+")
    note = commands.add_parser("note")
    note.add_argument("file")
    for sub in (comment, note):
        source = sub.add_mutually_exclusive_group(required=True)
        source.add_argument("--text")
        source.add_argument("--file", dest="text_file")

    args = parser.parse_args()
    dry_run = args.dry_run
    config = load_config()

    def text_argument() -> str:
        return args.text if args.text is not None else pathlib.Path(args.text_file).read_text()

    try:
        if args.command == "get":
            output = api("GET", f"/task/{args.id}?include_markdown_description=true&include_subtasks=true")
        elif args.command == "create":
            body = pathlib.Path(args.body_file).read_text() if args.body_file else ""
            output = create_task(config, args.name, args.parent, args.kind, body, args.stage)
        elif args.command == "stage":
            output = set_stage(config, args.id, args.stage)
        elif args.command == "comment":
            output = add_comment(args.id, text_argument())
        elif args.command == "block":
            api("POST", f"/task/{args.id}/dependency", {"depends_on": args.by})
            output = {"id": args.id, "blockedBy": args.by}
        elif args.command == "push":
            results, failures = [], []
            for ticket_file in sorted((pathlib.Path(f) for f in args.files), key=ticket_order):
                try:
                    results.append(push_file(config, ticket_file, args.root))
                except Exception as error:  # the file stays as it is; the failure is logged
                    log_failure(ticket_file, str(error))
                    failures.append({"file": ticket_file.name, "error": str(error)})
            output = {"pushed": results, "failures": failures}
        else:  # note
            ticket_file = pathlib.Path(args.file)
            text = text_argument()
            content = ticket_file.read_text()
            if "## Comments" not in content:
                content = content.rstrip("\n") + "\n\n## Comments\n"
            stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            ticket_file.write_text(content.rstrip("\n") + f"\n\n### {stamp}\n\n{text.strip()}\n")
            mirrored = CLICKUP_LINE.search(content)
            output = {"file": ticket_file.name, "mirrored": False}
            if mirrored:
                try:
                    add_comment(mirrored.group(1), text)
                    output["mirrored"] = True
                except Exception as error:
                    log_failure(ticket_file, str(error))
                    output["error"] = str(error)
    except RuntimeError as error:
        fail(str(error))
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
