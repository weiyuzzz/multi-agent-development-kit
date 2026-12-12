"""Read-only Git checks for human-operated, trusted workspaces."""

import json
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from .errors import PolicyViolation
from .github_adapter import _validate_assignment_packet, _validate_handoff_report, _validate_id


def add_workspace_commands(commands):
    for name in ("checkpoint", "resume"):
        parser = commands.add_parser(name, help=f"Check a manual {name} against Git origin")
        parser.add_argument("--packet", required=True, type=Path)
        parser.add_argument("--workspace", type=Path, default=Path.cwd())
        if name == "resume":
            parser.add_argument("--report", required=True, type=Path)
            parser.add_argument(
                "--previous-stopped",
                action="store_true",
                required=True,
                help="Leader has confirmed the previous session stopped",
            )
        else:
            parser.add_argument("--session-id", required=True)
            parser.add_argument("--output", required=True, type=Path)
            for flag in ("completed", "remaining", "changed-file", "blocker"):
                parser.add_argument("--" + flag, action="append", default=[])
            parser.add_argument(
                "--test", nargs=2, metavar=("COMMAND", "RESULT"), action="append", default=[]
            )


def _git(root, *args):
    try:
        proc = subprocess.run(
            ["git", "--no-optional-locks", *args],
            cwd=root,
            check=False,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=35,
        )
    except subprocess.TimeoutExpired:
        raise PolicyViolation(f"Git {args[0]} timed out") from None
    if proc.returncode:
        # Remote URLs and credential helper errors can contain sensitive information.
        raise PolicyViolation(f"Git {args[0]} failed. Check checkout, network and Git access.")
    return proc.stdout.decode("utf-8", errors="replace").strip()


def _check_origin(root, repository):
    url = _git(root, "remote", "get-url", "origin")
    if not re.fullmatch(
        r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
        + re.escape(repository)
        + r"(?:\.git)?/?",
        url,
        re.IGNORECASE,
    ):
        raise PolicyViolation("Git origin must match the assigned GitHub repository")


def _check_tip(root, packet):
    _check_origin(root, packet["issue_ref"].split("#")[0])
    ref = "refs/heads/" + packet["branch"]
    if _git(root, "symbolic-ref", "HEAD") != ref:
        raise PolicyViolation("Check out the assigned branch first")
    head = _git(root, "rev-parse", "--verify", "HEAD")
    remote = _git(root, "ls-remote", "--exit-code", "--refs", "origin", ref)
    if remote != f"{head}\t{ref}":
        raise PolicyViolation("Local HEAD and origin differ. Reconcile before continuing.")
    if _git(root, "status", "--porcelain", "--untracked-files=normal", "--ignore-submodules=none"):
        raise PolicyViolation("Workspace has uncommitted or untracked changes")
    return head


def run_workspace_command(args):
    packet = json.loads(args.packet.read_text(encoding="utf-8-sig"))
    _validate_assignment_packet(packet)
    if packet["assignment_type"] != "active" or not packet.get("preferred_worker_agent_id"):
        raise PolicyViolation("Expected an Active packet with a designated Worker")
    head = _check_tip(args.workspace, packet)
    common = {key: packet[key] for key in ("schema_version", "project_id", "issue_ref", "branch")}
    if args.command == "checkpoint":
        _validate_id(args.session_id, "session_id")
        report = dict(
            common,
            assignment_id=packet["assignment_id"],
            handoff_id="handoff_" + uuid4().hex,
            from_session_id=args.session_id,
            checkpoint_commit=head,
            checkpoint_pushed=True,
            completed=args.completed,
            remaining=args.remaining,
            changed_files=args.changed_file,
            tests_run=[{"command": c, "result": r} for c, r in args.test],
            blockers=args.blocker,
            created_at=datetime.now(UTC).isoformat(),
        )
        _validate_handoff_report(report)
        with args.output.open("x", encoding="utf-8") as out:
            json.dump(report, out, indent=2, ensure_ascii=False)
        print(json.dumps({"draft": str(args.output), "checkpoint": head, "published": False}))
    else:
        report = json.loads(args.report.read_text(encoding="utf-8-sig"))
        _validate_handoff_report(report)
        if report["assignment_id"] == packet["assignment_id"]:
            raise PolicyViolation("The Leader must issue a new assignment ID")
        if any(report[key] != value for key, value in common.items()):
            raise PolicyViolation("Handoff and replacement packet do not match")
        if head != report["checkpoint_commit"]:
            raise PolicyViolation("Checkpoint is stale. Ask the Leader to reconcile.")
        print(
            json.dumps(
                {
                    "workspace_verified": True,
                    "lease_granted": False,
                    "checkpoint": head,
                    "remaining": report["remaining"],
                    "blockers": report["blockers"],
                },
                indent=2,
            )
        )
    return 0
