"""Read-only Git checks for human-operated, trusted workspaces."""

import hashlib
import json
import re
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from .device import retry_reads_enabled
from .errors import PolicyViolation
from .github_adapter import _validate_assignment_packet, _validate_handoff_report, _validate_id
from .models import acceptance_checklist


def add_workspace_commands(commands):
    for name in ("workspace", "checkpoint", "resume"):
        parser = commands.add_parser(name, help=f"Check a manual {name} against Git origin")
        parser.add_argument("--packet", required=True, type=Path)
        parser.add_argument(
            "--workspace", type=Path, help="Explicit trusted checkout or subdirectory"
        )
        parser.add_argument("--expect-commit", help="Require this full local commit SHA")
        if name == "workspace":
            parser.add_argument(
                "--remember", action="store_true", help="Bind this checkout to the assignment"
            )
            continue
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
            for flag in ("completed", "remaining", "changed-file", "blocker", "next-step", "known-pitfall", "passed"):
                parser.add_argument("--" + flag, action="append", default=[])
            parser.add_argument(
                "--test", nargs=2, metavar=("COMMAND", "RESULT"), action="append", default=[]
            )


def _git(root, *args):
    attempts = 3 if args[0] == "ls-remote" and retry_reads_enabled() else 1
    for attempt in range(attempts):
        if attempt:
            print("Retrying Git remote read.", file=sys.stderr, flush=True)
            time.sleep(2 ** (attempt - 1))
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
            if attempt + 1 < attempts:
                continue
            raise PolicyViolation(f"Git {args[0]} timed out") from None
        if not proc.returncode or attempts == 1 or not any(
            marker in proc.stderr.lower()
            for marker in (b"connection reset", b"could not resolve host", b"failed to connect",
                           b"timed out", b"ssl_error_syscall", b"early eof", b"error: 502",
                           b"error: 503", b"error: 504")
        ):
            break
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


def _binding(packet):
    identity = [
        packet[key]
        for key in ("project_id", "issue_ref", "assignment_id", "preferred_worker_agent_id")
    ]
    key = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    return Path.home() / ".madk" / "workspaces" / f"{key}.json"


def _remember(path, root):
    if path.resolve().is_relative_to(root):
        raise PolicyViolation("Cannot save a local binding inside the assigned workspace")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path.parent, mode="w", encoding="utf-8", delete=False
    ) as out:
        tmp = Path(out.name)
        json.dump({"schema_version": "1.0", "root": str(root)}, out)
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def _cache_after_success(packet, root):
    try:
        _remember(_binding(packet), root)
    except (OSError, PolicyViolation):
        print("Warning: could not remember workspace. Use --workspace next time.", file=sys.stderr)


def _resolve_workspace(args, packet):
    binding = _binding(packet)
    remember = args.command == "workspace" and args.remember
    saved = None
    location = args.workspace
    if location is None and not remember:
        try:
            data = json.loads(binding.read_text(encoding="utf-8"))
        except FileNotFoundError:
            location = Path.cwd()
        else:
            if (
                not isinstance(data, dict)
                or data.get("schema_version") != "1.0"
                or not isinstance(data.get("root"), str)
                or not Path(data["root"]).is_absolute()
            ):
                raise PolicyViolation(
                    "Invalid saved workspace. Use workspace --remember to repair it."
                )
            location = saved = Path(data["root"])
    location = location or Path.cwd()
    if not location.is_dir():
        raise PolicyViolation(
            "Workspace missing. Run workspace --remember in the correct checkout."
        )
    root = Path(_git(location, "rev-parse", "--show-toplevel")).resolve(strict=True)
    if saved is not None and saved != root:
        raise PolicyViolation(
            "Saved Git root changed. Check the checkout and run workspace --remember."
        )
    if not location.resolve().is_relative_to(root):
        raise PolicyViolation(
            "Git resolved a different workspace. Check Git environment variables."
        )
    _check_origin(root, packet.get("delivery_repository", packet["issue_ref"].split("#")[0]))
    ref = "refs/heads/" + packet["branch"]
    if _git(root, "symbolic-ref", "HEAD") != ref:
        raise PolicyViolation("Check out the assigned branch first")
    head = _git(root, "rev-parse", "--verify", "HEAD")
    if args.expect_commit is not None and args.expect_commit.lower() != head:
        raise PolicyViolation(
            f"Expected commit {args.expect_commit}, found {head} in {root}. Check the Worker checkout."
        )
    if remember:
        _remember(binding, root)
    return root, head, ref


def _check_tip(root, head, ref):
    remote = _git(root, "ls-remote", "--exit-code", "--refs", "origin", ref)
    if remote != f"{head}\t{ref}":
        raise PolicyViolation("Local HEAD and origin differ. Reconcile before continuing.")
    if _git(root, "status", "--porcelain", "--untracked-files=normal", "--ignore-submodules=none"):
        raise PolicyViolation("Workspace has uncommitted or untracked changes")


def run_workspace_command(args):
    packet = json.loads(args.packet.read_text(encoding="utf-8-sig"))
    _validate_assignment_packet(packet)
    if packet["assignment_type"] != "active" or not packet.get("preferred_worker_agent_id"):
        raise PolicyViolation("Expected an Active packet with a designated Worker")
    root, head, ref = _resolve_workspace(args, packet)
    if args.command == "workspace":
        print(root)
        return 0
    _check_tip(root, head, ref)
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
            acceptance_checklist=acceptance_checklist(packet, args.passed),
            next_steps=args.next_step,
            known_pitfalls=args.known_pitfall,
            created_at=datetime.now(UTC).isoformat(),
        )
        _validate_handoff_report(report)
        with args.output.open("x", encoding="utf-8") as out:
            json.dump(report, out, indent=2, ensure_ascii=False)
        _cache_after_success(packet, root)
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
        _cache_after_success(packet, root)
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
