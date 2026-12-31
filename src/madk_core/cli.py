"""MADK command-line helpers for project bootstrap and validation."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .config import load_document, validate_project_config
from .doctor import add_doctor, doctor
from .e2e_acceptance import add_e2e_commands, run_e2e_command
from .errors import MadkError
from .event_store import JsonlEventStore
from .github_cli import add_github_subcommands, run_github_command
from .self_check import add_self_check, check_repo, self_check
from .worker import add_worker_commands, run_worker
from .workspace import add_workspace_commands, run_workspace_command


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def init_project(
    path: Path, *, project_id: str, name: str, leader_agent_id: str, repository: str,
    json_only: bool = False, default_branch: str = "main", smoke_command: list[str] | None = None,
) -> None:
    madk = path / ".madk"
    if not default_branch.strip():
        raise ValueError("default_branch must be nonempty")
    target: dict[str, Any] = {
        "full_name": repository, "role": "primary", "default_branch": default_branch,
    }
    if smoke_command is not None:
        target["smoke_command"] = smoke_command
    config = {
        "schema_version": "1.0",
        "project_id": project_id,
        "name": name,
        "leader": {"agent_id": leader_agent_id, "mode": "manager_only"},
        "repositories": [target],
        "policies": {
            "dispatch": {"version": "1.0", "paused": True, "outcomes": {}},
            "max_active_per_worker": 1,
            "max_reserved_per_worker": 1,
            "account_usage_index": "global_registry",
            "max_active_per_account_per_project": 1,
            "cross_project_active_allowed": True,
            "leader_dispatch_mode": "serial_during_pr_review",
            "unknown_session_releases_lease": False,
        },
    }
    errors = validate_project_config(config)
    if errors:
        raise ValueError("; ".join(errors))
    try:
        madk.mkdir(parents=True, exist_ok=False)
    except FileExistsError as exc:
        raise ValueError(f"{madk} already exists. Initialize only a new project.") from exc
    agents_data = {"schema_version": "1.0", "agents": []}
    yaml = None
    if not json_only:
        try:
            import yaml  # type: ignore[import-not-found]
        except ImportError:
            pass
    if yaml is None:
        project_config_path = madk / "project.json"
        _write_json(project_config_path, config)
        _write_json(madk / "agents.json", agents_data)
    else:
        project_config_path = madk / "project.yml"
        for target, data in ((project_config_path, config), (madk / "agents.yml", agents_data)):
            target.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    _write_json(madk / "snapshots" / "current.json", {"schema_version": "1.0", "revision": 0, "assignments": []})
    (madk / "events").mkdir(parents=True, exist_ok=True)
    (madk / "events" / "events.jsonl").touch(exist_ok=True)
    (madk / "assignments").mkdir(parents=True, exist_ok=True)
    (madk / "handoffs").mkdir(parents=True, exist_ok=True)
    print(f"Initialized MADK project metadata at {madk} (config: {project_config_path.name})")
    if smoke_command is None:
        print(
            "Before Worker start, set repositories[0].smoke_command to a trusted argv array "
            f'and run madk validate-project "{project_config_path}" --require-smoke.',
            file=sys.stderr,
        )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="madk", description="Multi-Agent Development Kit tools")
    parser.add_argument("--version", action="version", version=f"madk {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    preview = sub.add_parser("check-dispatch", help="Offline plan check, grants no execution rights")
    preview.add_argument("--registry", type=Path)
    for name in ("project", "packet", "events"):
        preview.add_argument("--" + name, required=True, type=Path)
    add_doctor(sub)
    add_self_check(sub)
    layout = sub.add_parser("check-repo", help="Report business repository layout as JSON (read-only)")
    layout.add_argument("path", type=Path)
    init = sub.add_parser("init", help="Create a starter .madk directory")
    init.add_argument("path", type=Path)
    init.add_argument("--json", action="store_true", help="Write JSON for device enrollment even with PyYAML installed")
    init.add_argument("--project-id", required=True)
    init.add_argument("--name", required=True)
    init.add_argument("--leader-agent-id", required=True)
    init.add_argument("--repository", required=True, help="owner/repository")
    init.add_argument("--default-branch", default="main", help="Business repository default branch")
    init.add_argument(
        "--smoke-command", metavar="JSON",
        help="Trusted startup check as a JSON argument array. Stored without executing it.",
    )

    validate = sub.add_parser("validate-project", help="Validate a project.yml or project.json")
    validate.add_argument("path", type=Path)
    validate.add_argument(
        "--require-smoke", action="store_true",
        help="Require default_branch and smoke_command for every repository (offline only)",
    )

    events = sub.add_parser("validate-events", help="Validate the basic shape of an event JSONL file")
    events.add_argument("path", type=Path)

    add_e2e_commands(sub)
    add_github_subcommands(sub)
    add_workspace_commands(sub)
    add_worker_commands(sub)
    auto = sub.add_parser("automate", allow_abbrev=False)
    auto.add_argument("--manifest", type=Path, required=True)
    auto.add_argument("--worker", help=argparse.SUPPRESS)
    auto.add_argument("--assignment", help=argparse.SUPPRESS)
    auto.add_argument("--confirm-merge", action="store_true")
    from .worker_host.flow import add_commands
    add_commands(sub)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "automate":
            from .automation import run
            return run(args)
        if getattr(args, "leader_report", False):
            from .leader_tools import run
            return run(args)
        if args.command in ("worker", "leader"):
            from .worker_host.flow import run
            return run(args)
        if args.command == "check-dispatch":
            from .decisions import gate
            from .github_adapter import _parse_jsonl, _validate_assignment_packet
            from .planning import require
            project = load_document(args.project)
            packet = load_document(args.packet)
            _validate_assignment_packet(packet)
            require(not validate_project_config(project), "invalid project")
            require(project["project_id"] == packet["project_id"], "different project")
            require(packet["issue_ref"].split("#")[0] in
                    {repo["full_name"] for repo in project["repositories"]}, "foreign repository")
            require(packet.get("created_by_leader") == project["leader"]["agent_id"]
                    and packet.get("preferred_worker_agent_id"), "missing Leader or Worker binding")
            events = _parse_jsonl(args.events.read_text(encoding="utf-8"))
            result = gate(project, packet, events, load_document(args.registry) if args.registry else None)
            print(json.dumps(result))
            return 0
        if args.command == "doctor":
            return doctor(args)
        if args.command == "check-repo":
            result = check_repo(args.path)
            print(json.dumps(result))
            return 0 if result["ok"] else 1
        if args.command == "self-check":
            return self_check(args)
        if args.command == "init":
            command = None
            if args.smoke_command is not None:
                try:
                    command = json.loads(args.smoke_command)
                except json.JSONDecodeError:
                    raise ValueError("--smoke-command expects a JSON argument array") from None
                if not isinstance(command, list):
                    raise ValueError("--smoke-command expects a JSON argument array")
            init_project(
                args.path,
                project_id=args.project_id,
                name=args.name,
                leader_agent_id=args.leader_agent_id,
                repository=args.repository,
                json_only=args.json,
                default_branch=args.default_branch,
                smoke_command=command,
            )
            return 0
        if args.command == "validate-project":
            data = load_document(args.path)
            errors = validate_project_config(data, require_smoke=args.require_smoke)
            if errors:
                print("Project configuration is invalid:")
                for error in errors:
                    print(f"- {error}")
                return 1
            print("Project configuration is valid.")
            return 0
        if args.command == "validate-events":
            store = JsonlEventStore(args.path)
            events = store.read_all()
            ids: set[str] = set()
            idempotency_keys: set[str] = set()
            required = {"event_id", "event_type", "project_id", "idempotency_key", "schema_version"}
            for index, event in enumerate(events, start=1):
                missing = required - event.keys()
                if missing:
                    raise ValueError(f"Event {index} missing fields: {', '.join(sorted(missing))}")
                if event["event_id"] in ids:
                    raise ValueError(f"Duplicate event_id at event {index}: {event['event_id']}")
                if event["idempotency_key"] in idempotency_keys:
                    raise ValueError(f"Duplicate idempotency_key at event {index}")
                ids.add(event["event_id"])
                idempotency_keys.add(event["idempotency_key"])
            print(f"Event log is valid ({len(events)} events).")
            return 0
        if args.command in ("workspace", "checkpoint", "resume"):
            return run_workspace_command(args)
        if args.command in ("start", "handoff", "submit"):
            return run_worker(args)
        if args.command == "e2e-drill":
            return run_e2e_command(args)
        if args.command == "github":
            return run_github_command(args)
    except (OSError, ValueError, RuntimeError, MadkError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
