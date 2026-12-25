"""One verified local claim, one isolated model turn, two human approvals."""

import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

from .. import worker
from ..codex_session.launch import _verify_claim
from ..delivery import _business
from ..dispatch_watch import _digest
from ..github_client import GitHubApiError
from ..workspace import _check_tip, _git
from .claim import _head, _snapshot
from .runner import Blocked, develop, profile, require, verify
from .store import StateStore


@contextmanager
def _no_hooks():
    index = int(os.environ.get("GIT_CONFIG_COUNT", "0"))
    updates = {
        "GIT_CONFIG_COUNT": str(index + 1),
        f"GIT_CONFIG_KEY_{index}": "core.hooksPath",
        f"GIT_CONFIG_VALUE_{index}": "/dev/null",
    }
    old = {k: os.environ.get(k) for k in updates}
    os.environ.update(updates)
    try:
        yield
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _approve(action):
    require(sys.stdin.isatty() and sys.stderr.isatty(), "Interactive terminal required")
    challenge = ("RUN" if action == "execute" else "DELIVER") + " " + secrets.token_hex(8)
    start = time.monotonic()
    print(f"Type {challenge} within 300 seconds to approve this step", file=sys.stderr, flush=True)
    require(
        input() == challenge and time.monotonic() - start <= 300, "Confirmation declined or expired"
    )


def _safe(name):
    for part in name.split("/"):
        require(
            re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", part)
            and not part.endswith(".")
            and not re.fullmatch(r"(?i:con|nul|prn|aux|com\d|lpt\d)", part.split(".")[0]),
            "Unsafe scope path",
        )


def _tree(root, *, checkout=False):
    files = {}

    def walk(path):
        for entry in path.iterdir():
            if checkout and path == root and entry.name == ".git":
                continue
            require(
                not entry.is_symlink()
                and not (
                    getattr(entry.lstat(), "st_file_attributes", 0)
                    & stat.FILE_ATTRIBUTE_REPARSE_POINT
                )
                and entry.name.lower().rstrip(" .") not in {".git", ".codex", ".agents"},
                "Unsafe project entry",
            )
            if entry.is_dir():
                walk(entry)
            else:
                require(entry.is_file() and entry.stat().st_nlink == 1, "Expected ordinary files")
                files[entry.relative_to(root).as_posix()] = hashlib.sha256(
                    entry.read_bytes()
                ).hexdigest()

    require(
        root.is_dir()
        and not root.is_symlink()
        and not (
            getattr(root.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ),
        "Invalid workspace",
    )
    walk(root)
    return files


def _changes(root, work, packet):
    before = _tree(root, checkout=True)
    after = _tree(work)
    delta = {name: value for name, value in after.items() if before.get(name) != value}
    require(
        before.keys() <= after.keys() and delta and delta.keys() <= set(packet["scope"]),
        "Expected additions or edits only within the assignment scope",
    )
    return delta


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _publish(folder, packet, session, head, changes, tests, timeout, recheck):
    root = folder / "repo"
    work = folder / "work"
    evidence = verify(work, tests, timeout)
    recheck()
    require(changes == _changes(root, work, packet), "Tested files changed")
    approved = {}
    for name, digest in changes.items():
        data = (work / name).read_bytes()
        require(hashlib.sha256(data).hexdigest() == digest, "Content changed")
        # Git for Windows may normalize CRLF on add. Reject all other content transforms.
        approved[name] = {
            hashlib.sha1(
                b"blob " + str(len(blob)).encode() + b"\0" + blob, usedforsecurity=False
            ).hexdigest()
            for blob in (data, data.replace(b"\r\n", b"\n"))
        }
        dest = root / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    _git(root, "--literal-pathspecs", "add", "--", *changes)
    _git(root, "diff", "--cached", "--check", head)
    _git(root, "commit", "-m", "Implement " + packet["issue_ref"])
    commit = _git(root, "rev-parse", "HEAD")
    require(_git(root, "rev-parse", "HEAD^") == head, "Unexpected commit parent")
    for name, blobs in approved.items():
        require(_git(root, "rev-parse", commit + ":" + name) in blobs, "Commit content changed")
    evidence.append(("git diff --check " + head + " HEAD", "passed"))
    submit = SimpleNamespace(
        command="submit",
        session=session,
        completed=["Implemented " + packet["issue_ref"]],
        test=evidence,
        publish=None,
    )
    preview = worker._deliver(submit, folder)
    require(
        not preview["existing_pr"] and set(preview["preview"]["changed_files"]) == changes.keys(),
        "Unexpected delivery diff",
    )
    recheck(committed=commit)
    submit.publish = commit
    result = worker._deliver(submit, folder)
    require(
        result["delivery"]["delivery_persisted"]
        and not result["lease_released"]
        and result["commit"] == commit,
        "Verify delivery manually",
    )
    return result


def _preflight(adapter, credential, args, *, store=None, expected=None):
    """Retry only a fresh, read-only snapshot before the terminal challenge."""
    for attempt in range(3):
        try:
            revision, key, status, packet, events = _snapshot(adapter, credential, args.device)
            require(
                status == "would_claim" and packet["assignment_id"] == args.assignment_id,
                "No matching active assignment",
            )
            repo, base = _business(adapter, packet)
            binding = key, packet, repo, base
            if store is not None:
                require(binding == expected, "Claim or project changed")
                _verify_claim(store, key, packet, events)
                require(_head(adapter) == revision, "Project changed during preview")
            return binding
        except GitHubApiError as exc:
            if (
                exc.method != "GET"
                or exc.status_code not in (0, 408, 500, 502, 503, 504)
                or attempt == 2
            ):
                raise Blocked(f"Before confirmation: {api_failure(exc)}. Keep the claim.") from None
            print(
                f"{api_failure(exc)}. Restarting read-only preview ({attempt + 2}/3).",
                file=sys.stderr,
                flush=True,
            )
            time.sleep(2**attempt)


def api_failure(exc):
    """Report only known operations and a numeric HTTP status, never upstream data."""
    path = (exc.path or "").partition("?")[0].split("/")
    category = "other"
    if path == ["", "user"]:
        category = "identity"
    elif len(path) >= 4 and path[1] == "repos":
        category = "repository"
        if len(path) > 4 and path[4] in (
            "contents",
            "commits",
            "issues",
            "pulls",
            "branches",
            "compare",
        ):
            category = path[4]
            if category == "issues" and path[-1] == "comments":
                category = "comments"
            if category == "contents" and len(path) > 6 and path[5] == ".madk":
                section = path[6].split(".")[0]
                if section in (
                    "events",
                    "assignments",
                    "project",
                    "agents",
                    "sessions",
                    "deliveries",
                ):
                    category = section
    method = exc.method if exc.method in ("GET", "POST", "PUT", "PATCH", "DELETE") else "API"
    status = exc.status_code
    reason = "invalid response"
    if status == 0:
        reason = "no HTTP response"
    elif type(status) is int and 100 <= status <= 599:
        reason = f"HTTP {status}"
        if status in (403, 429):
            reason += " (check access and rate limits)"
        elif status == 401:
            reason += " (check gh login)"
        elif 200 <= status < 300:
            reason += " (invalid response)"
    return f"GitHub {method} {category}: {reason}"


def stage(adapter, credential, args):
    store = StateStore(args.state_dir, read_only=True)
    key, packet, repo, base = _preflight(adapter, credential, args)
    tests = profile(packet, base)
    for name in packet["scope"]:
        _safe(name)
    session = "auto-" + _digest([args.project_repository.lower(), *key, args.assignment_id])[:32]
    folder = Path.home() / ".madk" / "runs" / hashlib.sha256(session.encode()).hexdigest()
    root = folder / "repo"
    work = folder / "work"
    receipt = folder / "execution.json"
    execute = args.action == "execute"

    def check_claim():
        rev, current, state, bound, events = _snapshot(adapter, credential, args.device)
        require(
            current == key
            and state == "would_claim"
            and bound == packet
            and _business(adapter, packet) == (repo, base),
            "Claim or project changed",
        )
        _verify_claim(store, key, packet, events)
        require(_head(adapter) == rev, "Project changed")

    def recheck(committed=None):
        check_claim()
        ctx = _read(folder / "context.json")
        require(
            ctx["packet"] == packet
            and ctx["project"] == args.project_repository
            and ctx["device"] == args.device
            and ctx["session"] == session
            and ctx["root"] == str(root.resolve())
            and ctx["base"] == base
            and ctx["checkpoint"] == head
            and root.is_dir()
            and worker._checkout(root, repo, packet["branch"]) == (committed or head),
            "Session or checkout changed",
        )
        for branch in (base, packet["branch"]):
            _check_tip(root, head, "refs/heads/" + branch)

    with store.host_lock(*key), _no_hooks():
        _preflight(adapter, credential, args, store=store, expected=(key, packet, repo, base))
        preview = {
            "action": args.action,
            "session": session,
            "worker": key[1],
            "assignment_id": args.assignment_id,
            "issue": packet["issue_ref"],
            "branch": packet["branch"],
            "goal": packet["goal"],
            "scope": packet["scope"],
            "tests": tests,
            "packet_sha256": _digest(packet),
            "workspace": str(work),
        }
        if execute:
            require(not folder.exists(), "Existing session. Inspect before recovery.")
        else:
            head = _read(folder / "context.json")["checkpoint"]
            recheck()
            changes = _changes(root, work, packet)
            require(
                _read(receipt)
                == {
                    "schema_version": "1.0",
                    "session": session,
                    "packet_sha256": _digest(packet),
                    "checkpoint": head,
                    "changes": changes,
                },
                "Execution receipt mismatch",
            )
            preview.update(changes=changes, checkpoint=head)
        print(json.dumps(preview), flush=True)
        if not args.confirm:
            return 0
        _approve(args.action)
        if execute:
            check_claim()
            folder.mkdir(mode=0o700, parents=True)
            start = SimpleNamespace(
                session=session,
                device=args.device,
                project_repository=args.project_repository,
                issue=packet["issue_ref"],
                previous_stopped=False,
                workspace=None,
                expected_packet=packet,
            )
            head = worker._start(start, folder)["head"]
            recheck()
            initial = _tree(root, checkout=True)
            shutil.copytree(root, work, symlinks=True, ignore=shutil.ignore_patterns(".git"))
            require(_tree(work) == initial, "Copy mismatch")
            develop(work, packet, args.timeout)
            recheck()
            changes = _changes(root, work, packet)
            result = {
                "schema_version": "1.0",
                "session": session,
                "packet_sha256": _digest(packet),
                "checkpoint": head,
                "changes": changes,
            }
            worker._save_once(receipt, result)
            result = dict(result, status="local_changes_ready_for_review", workspace=str(work))
        else:
            recheck()
            require(changes == _changes(root, work, packet), "Files changed during approval")
            result = _publish(folder, packet, session, head, changes, tests, args.timeout, recheck)
        print(json.dumps(result), flush=True)
        return 0
