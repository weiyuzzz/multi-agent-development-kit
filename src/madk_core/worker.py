"""Supervised Worker commands. The Leader retains execution and review authority."""

import hashlib
import json
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from .decisions import gate
from .delivery import _business, _pull, _pulls, _require, pr_text, predecessor, require_clean
from .device import GhClient, device_secret
from .errors import AssignmentCommentMissing, PolicyViolation
from .github_adapter import GitHubProjectAdapter, _validate_handoff_report, _validate_id
from .issue_ref import validate_issue_ref
from .models import acceptance_checklist, validate_checklist, validate_handoff_notes
from .worker_host.runner import Blocked, _process
from .workspace import _binding, _check_origin, _check_tip, _git, _remember


def add_worker_commands(commands):
    start = commands.add_parser(
        "start", help="Register a supervised Worker and check out its assigned branch"
    )
    start.add_argument("session", help="New unique Session ID, reused only to retry this operation")
    start.add_argument("--project-repository", required=True)
    start.add_argument("--device", required=True)
    start.add_argument("--issue", required=True)
    start.add_argument(
        "--workspace", type=Path, help="Trusted existing checkout or new clone destination"
    )
    start.add_argument(
        "--previous-stopped", action="store_true", help="Leader confirmed safe takeover"
    )
    for command in ("handoff", "submit"):
        deliver = commands.add_parser(
            command, help=f"Preview {command} or publish the specified commit"
        )
        deliver.add_argument("session")
        deliver.add_argument("--completed", action="append", required=True)
        deliver.add_argument(
            "--test", nargs=2, action="append", required=True, metavar=("COMMAND", "RESULT")
        )
        deliver.add_argument(
            "--publish", metavar="FULL_SHA", help="Push this commit and publish the report"
        )
        if command == "handoff":
            deliver.add_argument(
                "--context-tokens", type=int, help="Measured task input + output tokens (default unknown)"
            )
            deliver.add_argument("--next-step", action="append", default=[])
            deliver.add_argument("--known-pitfall", action="append", default=[])
            deliver.add_argument("--remaining", action="append", required=True)
            deliver.add_argument("--blocker", action="append", default=[])


def _save_once(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8") as out:
            json.dump(data, out, indent=2)
    except FileExistsError:
        _require(
            json.loads(path.read_text(encoding="utf-8")) == data,
            "Saved operation differs. Review the original session before retrying.",
        )


def _current(adapter, issue, actor, *, retry=None, submit=None):
    adapter.get_issue(issue, allow_closed=False)
    config = adapter.load_project_config()
    history = [
        e
        for e in adapter.read_events()
        if e["aggregate_type"] == "assignment" and e["payload"].get("issue_ref") == issue
    ]
    _require(history, "No Leader assignment for this Issue")
    last = history[-1]
    if submit and last["event_type"] == "assignment.delivered":
        _require(
            last["actor_id"] == actor["agent_id"]
            and last["aggregate_id"] == submit["assignment_id"]
            and last["payload"]["from_session_id"] == submit["from_session_id"]
            and last["payload"]["checkpoint_commit"] == submit["checkpoint_commit"],
            "Different delivery already recorded",
        )
        saved = adapter.get_assignment_packet(issue, submit["assignment_id"])
        repo = adapter.delivery_repository(saved, config)
        _require(_pulls(adapter, repo, submit["branch"]), "Missing delivered PR")
        history = history[:-1]
    if retry and last["event_type"] == "assignment.handed_off":
        _require(
            last["payload"].get("handoff_id") == retry and last["actor_id"] == actor["agent_id"],
            "A different handoff is already recorded",
        )
        history = history[:-1]
    _require(
        history and history[-1]["event_type"] == "assignment.created",
        "No current assignment. Ask the Leader to reconcile.",
    )
    event = history[-1]
    packet = adapter.get_assignment_packet(issue, event["aggregate_id"])
    leader = config["leader"]["agent_id"]
    _require(
        event["project_id"] == packet["project_id"] == config["project_id"]
        and event["actor_id"] == packet.get("created_by_leader") == leader
        and actor["agent_id"] == packet.get("preferred_worker_agent_id") != leader
        and packet["assignment_type"] == "active"
        and all(
            event["payload"].get(k) == packet[k]
            for k in ("branch", "preferred_worker_agent_id", "assignment_type")
        ),
        "Expected a matching Active assignment for this Worker",
    )
    marker = f"<!-- madk:assignment:{packet['assignment_id']} -->"
    check = adapter._inspect_marker_comments(issue, marker, packet)
    if not check["comment_ids"]:
        raise AssignmentCommentMissing("Reconcile the assignment comment first")
    _require(
        len(check["comment_ids"]) == 1 and check["equivalent_comment_ids"],
        "Reconcile the assignment comment first",
    )
    previous = predecessor(history[:-1], event)
    return packet, previous["payload"]["handoff_id"] if previous else None


def _remote_url(repo):
    return f"https://github.com/{repo}.git"


def _checkout(root, repo, branch):
    if not root.exists():
        root.parent.mkdir(parents=True, exist_ok=True)
        _git(
            root.parent,
            "clone",
            "--single-branch",
            "--branch",
            branch,
            "--",
            _remote_url(repo),
            str(root),
        )
    _require(
        Path(_git(root, "rev-parse", "--show-toplevel")).resolve() == root,
        "Use the exact checkout root",
    )
    _check_origin(root, repo)
    _require(_git(root, "symbolic-ref", "HEAD") == "refs/heads/" + branch, "Wrong checkout branch")
    return _git(root, "rev-parse", "--verify", "HEAD")


def _checklist(folder, packet):
    path = folder / "acceptance.json"
    if not path.exists() and not path.is_symlink():
        context = json.loads((folder / "context.json").read_text(encoding="utf-8"))
        if "checklist_version" not in context:
            return acceptance_checklist(packet)
    _require(not path.is_symlink() and path.is_file(), "Restore the session acceptance.json")
    rows = json.loads(path.read_text(encoding="utf-8-sig"))
    validate_checklist(rows, packet)
    return rows


def _smoke_command(adapter, repo, base):
    entries = [
        entry for entry in adapter.load_project_config()["repositories"]
        if entry["full_name"].casefold() == repo.casefold()
    ]
    if (
        len(entries) != 1
        or entries[0].get("default_branch") != base
        or not entries[0].get("smoke_command")
    ):
        raise Blocked(f"Configure smoke_command and default_branch ({base}) for {repo} before starting")
    return list(entries[0]["smoke_command"])


def _smoke(repo, base, command, expected_head=None):
    with tempfile.TemporaryDirectory(prefix="madk-smoke-") as temp:
        root = Path(temp).resolve() / "base"
        head = _checkout(root, repo, base)
        _require(expected_head is None or head == expected_head, "Unapproved smoke baseline")
        ref = "refs/heads/" + base
        _check_tip(root, head, ref)
        argv = [sys.executable, *command[1:]] if command[0] == "python" else command
        try:
            _process(argv, root, root.parent / "stdout", 120)
        except (OSError, subprocess.TimeoutExpired, PolicyViolation) as exc:
            raise Blocked(
                f"Smoke failed on {repo} {base}@{head}. Report to Leader, "
                "fix the baseline or smoke_command and retry before development."
            ) from exc
        _require(
            _git(root, "ls-remote", "--exit-code", "--refs", "origin", ref) == f"{head}\t{ref}",
            "Default branch changed during smoke. Retry start.",
        )
        return {"status": "passed", "branch": base, "commit": head}


def _start(args, folder):
    issue = validate_issue_ref(args.issue)
    adapter = getattr(args, "adapter", None) or GitHubProjectAdapter(GhClient(), args.project_repository)
    secret = device_secret(adapter, args.device)
    actor, _ = adapter._authenticate_actor(secret, args.device)

    def verify_start(packet):
        cfg = adapter.load_project_config()
        gate(cfg, packet, adapter.read_events(), adapter.load_agents_registry(), starting=True)
        _require(not packet["dependencies"] or "outcome_control" in cfg["policies"],
                 "A verified dependency baseline is required")
    packet, prev = _current(adapter, issue, actor)
    _require(packet == getattr(args, "expected_packet", packet), "Claim changed before start")
    verify_start(packet)
    _require(
        not prev or args.previous_stopped,
        "Leader must confirm the prior session stopped. Use --previous-stopped after confirmation.",
    )
    repo, base = _business(adapter, packet)
    _require(not _pulls(adapter, repo, packet["branch"]), "Existing PR. Ask the Leader to review.")
    command = _smoke_command(adapter, repo, base)
    if command != getattr(args, "expected_smoke", command):
        raise Blocked("Smoke command changed. Review the new preview and confirm again.")
    smoke = _smoke(repo, base, command, getattr(args, "expected_base_sha", None))
    _require(
        _current(adapter, issue, actor) == (packet, prev)
        and _business(adapter, packet) == (repo, base)
        and _smoke_command(adapter, repo, base) == command,
        "Assignment or smoke configuration changed. Retry start.",
    )
    if hasattr(args, "expected_packet"):
        folder.mkdir(mode=0o700, parents=True)
    root = (args.workspace or folder / "repo").resolve()
    _require(
        not folder.resolve().is_relative_to(root), "Keep session metadata outside the checkout"
    )
    head = _checkout(root, repo, packet["branch"])
    _check_tip(root, head, "refs/heads/" + packet["branch"])
    context = {
        "schema_version": "1.0",
        "project": args.project_repository,
        "session": args.session,
        "device": args.device,
        "root": str(root),
        "base": base,
        "checkpoint": head,
        "packet": packet,
    }
    context_path = folder / "context.json"
    if context_path.exists():
        existing = json.loads(context_path.read_text(encoding="utf-8"))
        if "checklist_version" in existing:
            context["checklist_version"] = "1.0"
        _require(
            existing == context,
            "Session already bound to another checkout or commit",
        )
    else:
        context["checklist_version"] = "1.0"
    adapter.register_session(args.session, actor_credential=secret, actor_id=args.device)
    report = None
    if prev:
        report = adapter.verify_transfer(
            issue, packet["assignment_id"], prev, args.session, actor_credential=secret
        )["report"]
        _require(report["checkpoint_commit"] == head, "Checkout differs from verified handoff")
        _save_once(folder / "report.json", report)
    _require(_current(adapter, issue, actor) == (packet, prev), "Assignment changed during startup")
    verify_start(packet)
    _save_once(folder / "packet.json", packet)
    _remember(_binding(packet), root)
    checklist = folder / "acceptance.json"
    if not checklist.exists() and (not context_path.exists() or "checklist_version" not in context):
        _save_once(checklist, acceptance_checklist(packet))
    rows = _checklist(folder, packet)
    _save_once(context_path, context)
    return {
        "acceptance_checklist": rows,
        "checklist_path": str(checklist),
        "smoke": smoke,
        "workspace": str(root),
        "packet": str(folder / "packet.json"),
        "session": args.session,
        "head": head,
        "assignment": packet,
        "handoff": report,
        "lease_granted": False,
    }


def _deliver(args, folder):
    ctx = json.loads((folder / "context.json").read_text(encoding="utf-8"))
    _require(ctx["schema_version"] == "1.0" and args.session == ctx["session"], "Session mismatch")
    adapter = getattr(args, "adapter", None) or GitHubProjectAdapter(GhClient(), ctx["project"])
    _require(adapter.project_repository == ctx["project"], "Wrong delivery project")
    secret = device_secret(adapter, ctx["device"])
    actor, _ = adapter._authenticate_actor(secret, ctx["device"])
    issue = validate_issue_ref(ctx["packet"]["issue_ref"])
    adapter._load_session_for_actor(
        args.session, project_id=ctx["packet"]["project_id"], actor=actor
    )
    receipt = folder / "delivery.json"
    saved = json.loads(receipt.read_text(encoding="utf-8")) if receipt.exists() else None
    retry = saved.get("handoff_id") if saved else None
    submit = saved if args.command == "submit" and not retry else None
    packet, _ = _current(adapter, issue, actor, retry=retry, submit=submit)
    _require(ctx["packet"] == packet, "Assignment changed since start")
    repo, base = _business(adapter, packet)
    _require(base == ctx["base"], "Base branch changed")
    branch = packet["branch"]
    root = Path(ctx["root"])
    _require(root.is_dir(), "Missing checkout. Do not substitute another clone.")
    head = _checkout(root, repo, branch)
    _require(args.publish is None or args.publish == head, "Publish requires the exact local HEAD")
    _require(
        not _git(
            root, "status", "--porcelain", "--untracked-files=normal", "--ignore-submodules=none"
        ),
        "Commit or clean local changes before delivery",
    )
    start = ctx["checkpoint"]
    _git(root, "merge-base", "--is-ancestor", start, head)
    _git(root, "diff", "--check", start, head)
    files = (
        _git(
            root,
            "-c",
            "core.quotePath=false",
            "diff",
            "--name-only",
            "--no-renames",
            "-z",
            start,
            head,
        )
        .rstrip("\0")
        .split("\0")
    )
    _require(files != [""], "No changes since start")
    evidence = args.completed + [item for pair in args.test for item in pair]
    if args.command == "handoff":
        evidence += args.remaining + args.blocker
    _require(all(entry.strip() for entry in evidence), "Provide non-empty delivery evidence")
    tests = [{"command": command, "result": result} for command, result in args.test]
    report = {
        "schema_version": "1.0",
        "assignment_id": packet["assignment_id"],
        "project_id": packet["project_id"],
        "issue_ref": issue,
        "from_session_id": args.session,
        "branch": branch,
        "checkpoint_commit": head,
        "changed_files": files,
        "completed": args.completed,
        "tests_run": tests,
    }
    # Old receipts retain their exact shape on retry.
    if saved is None or "acceptance_checklist" in saved:
        rows = _checklist(folder, packet)
        _require(rows == getattr(args, "expected_checklist", rows), "Acceptance checklist changed")
        report["acceptance_checklist"] = rows
    handoff = args.command == "handoff"
    if handoff:
        if args.next_step:
            report["next_steps"] = args.next_step
        if args.known_pitfall:
            report["known_pitfalls"] = args.known_pitfall
        validate_handoff_notes(report)
        tokens = getattr(args, "context_tokens", None)
        _require(tokens is None or tokens >= 0, "Provide nonnegative measured context tokens")
        # Keep pre-upgrade receipts byte-for-byte retryable.
        if not retry or saved["completed"] != args.completed or tokens is not None:
            value = "unknown" if tokens is None else str(tokens)
            report["completed"] = [*args.completed, f"Task context tokens (input + output): {value}"]
        report.update(
            handoff_id=retry or "handoff_" + uuid4().hex,
            remaining=args.remaining,
            blockers=args.blocker,
            created_at=saved["created_at"] if retry else datetime.now(UTC).isoformat(),
        )
    elif saved and retry:
        raise PolicyViolation("This session already has a handoff")
    elif not saved or "remaining" in saved:
        report.update(remaining=[], blockers=[])
        if args.publish and not saved:
            require_clean(report, packet)
    if saved:
        _require(saved == report, "Delivery changed. Retry with the original evidence and commit.")
    title, body = pr_text(report)
    existing = _pull(adapter, repo, branch, base, head, title, body)
    _require(not handoff or not existing, "PR already exists")
    ref = "refs/heads/" + branch
    url = _remote_url(repo)
    remote = _git(root, "ls-remote", "--exit-code", "--refs", url, ref)
    _require(
        remote in (f"{start}\t{ref}", f"{head}\t{ref}"),
        "Remote branch moved. Reconcile with the Leader.",
    )
    if existing:
        _require(remote == f"{head}\t{ref}", "Remote branch moved after PR creation")
    if args.publish is None:
        return {"preview": report, "published": False, "existing_pr": existing}
    _require(
        _current(adapter, issue, actor, retry=retry, submit=submit)[0] == packet,
        "Assignment changed before push",
    )
    _save_once(receipt, report)
    if getattr(args, "authorize", None):
        args.authorize(packet)
    if remote != f"{head}\t{ref}":
        _git(root, "push", "--no-follow-tags", url, f"{head}:{ref}")
    _check_tip(root, head, ref)
    _require(
        _current(adapter, issue, actor, retry=retry, submit=submit)[0] == packet,
        "Assignment changed during push",
    )
    if handoff:
        report["checkpoint_pushed"] = True
        _validate_handoff_report(report)
        result = adapter.publish_handoff(report, actor_credential=secret, actor_id=ctx["device"])
        _require(
            adapter.reconcile_issue_comments(issue)["status"] == "clean",
            "Reconcile Issue comments before release",
        )
    else:
        if getattr(args, "authorize", None):
            args.authorize(packet)
        pr = _pull(adapter, repo, branch, base, head, title, body, create=True)
        result = adapter.publish_delivery(report, pr, base, actor_credential=secret)
    return {
        "delivery": result,
        "commit": head,
        "requires_leader_review": True,
        "lease_released": result.get("lease_released", False),
    }


def run_worker(args):
    _validate_id(args.session, "session_id")
    folder = Path.home() / ".madk" / "runs" / hashlib.sha256(args.session.encode()).hexdigest()
    result = _start(args, folder) if args.command == "start" else _deliver(args, folder)
    print(json.dumps(result, indent=2))
    return 0
