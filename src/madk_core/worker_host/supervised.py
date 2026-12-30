"""One verified local claim, one isolated model turn, two human approvals."""

import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

from .. import worker
from ..codex_session.launch import _verify_claim
from ..delivery import _business
from ..device import ReadExhausted, transient_read
from ..dispatch_watch import _digest
from ..github_client import GitHubApiError
from ..workspace import _check_tip, _git
from .claim import _head, _snapshot
from .runner import Blocked, check_test_host, develop, profile, require, validate_turn, verify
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
    challenge = (
        {"execute": "RUN", "recover": "RECOVER", "deliver": "DELIVER"}[action]
        + " "
        + secrets.token_hex(8)
    )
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


def _host_write(work, initial, scope, files):
    """Validate the entire response before touching the private work copy."""
    require(_tree(work) == initial, "Read-only workspace changed")
    planned = {}
    known = {}
    for name in [*initial, *scope]:
        parts = name.split("/")
        for i in range(1, len(parts) + 1):
            prefix = "/".join(parts[:i])
            require(known.setdefault(prefix.casefold(), prefix) == prefix, "Ambiguous case in path")
    for item in files:
        require(
            isinstance(item, dict) and set(item) == {"path", "content"}, "Invalid file response"
        )
        name, text = item["path"], item["content"]
        require(
            isinstance(name, str) and name in scope and name not in planned,
            "Duplicate or out-of-scope output",
        )
        _safe(name)
        require(isinstance(text, str) and text and "\0" not in text, "Expected nonempty text")
        data = text.encode("utf-8")
        require(len(data) <= 512 * 1024, "File too large")
        dest = work / name
        require(not dest.is_dir() and (not dest.exists() or name in initial), "Conflicting file")
        planned[name] = data
    for name in planned:
        require(
            not any(
                parent.as_posix() in planned or parent.as_posix() in initial
                for parent in Path(name).parents
            ),
            "Conflicting file paths",
        )
    for name, data in planned.items():
        dest = work / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("wb" if name in initial else "xb") as out:
            out.write(data)
    require(
        _tree(work) == initial | {n: hashlib.sha256(d).hexdigest() for n, d in planned.items()},
        "Host file verification failed",
    )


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


def _goal_digest(folder):
    from ..lifecycle import digest
    return digest([_read(folder / name) for name in ("goal.json", "goal-result.json")])


def _revision_files(adapter, packet, repo, head):
    """Reuse only reviewed text from a direct child of this exact base."""
    key = packet["rework_of"]
    batch = next(b for b in adapter.load_project_config()["policies"]["outcome_control"]["batches"]
                 if b["id"] == "review-" + key)
    sha = batch["decisions"][0]["sha"]
    commit = adapter.client.get_json(f"/repos/{repo}/commits/{sha}")
    require(commit["sha"] == sha, "Wrong rework checkpoint")
    if [p["sha"] for p in commit["parents"]] != [head]:
        return sha, []
    entries = commit["files"]
    require(0 < len(entries) < 30 and all(e["status"] in ("added", "modified")
            and e["filename"] in packet["scope"] for e in entries),
            "Reconcile previous changes before rework")
    return sha, [
        {"path": e["filename"],
         "content": adapter.client.get_contents(repo, e["filename"], ref=sha).content}
        for e in entries
    ]


def _usage(folder, packet):
    usage = {}
    events = folder / "events.jsonl"
    if events.is_file():
        validate_turn(events, usage=usage)
    if (folder / "goal.json").exists():
        binding = _read(folder / "goal.json")
        result = _read(folder / "goal-result.json")
        require(not events.exists() and result["status"] == "complete" and result["turns"]
                and all(result[k] == binding[k] for k in ("thread", "binding")),
                "Incomplete goal evidence")
        usage.update(tokens=result["tokens"], goal_digest=_goal_digest(folder),
                     turns=len(result["turns"]))
    tokens = usage.get("tokens")
    budget = packet.get("context_budget")
    if budget is not None and tokens is not None and tokens > budget:
        usage["notice"] = "Over context_budget. Compact or save notes before further work."
    return usage


def _publish(folder, packet, session, head, changes, tests, timeout, recheck, usage, checklist,
             *, automatic=None, adapter=None, base_sha=None):
    root = folder / "repo"
    work = folder / "work"
    if automatic:
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            sample = Path(tmp) / "work"
            shutil.copytree(work, sample, symlinks=True)
            require(_tree(sample) == _tree(work), "Test input changed")
            evidence = verify(sample, tests, timeout)
            require(_tree(sample) == _tree(work), "Suite modified its inputs")
    else:
        require(all(row["passes"] for row in checklist), "Review acceptance.json passes before delivery")
        evidence = verify(work, tests, timeout)
    recheck()
    if "goal_digest" in usage:
        require(_goal_digest(folder) == usage["goal_digest"], "Goal evidence changed during tests")
    require(worker._checklist(folder, packet) == checklist, "Acceptance checklist changed during tests")
    require(changes == _changes(root, work, packet), "Tested files changed")
    if automatic:
        automatic(packet)
        require("goal_digest" in usage, "Automatic delivery requires Goal evidence")
        checklist = [dict(row, passes=True) for row in checklist]
        temp = folder / "acceptance.tmp"
        temp.write_text(json.dumps(checklist), encoding="utf-8")
        temp.replace(folder / "acceptance.json")
    require(all(row["passes"] for row in checklist), "Review acceptance.json passes before delivery")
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
    for command in packet["tests"]:
        if command.startswith("git diff --check origin/"):
            # Include the original Worker's changes when taking over a branch.
            start = base_sha or head
            _git(root, "diff", "--check", start + "...HEAD")
            evidence.append((command, "passed"))
    submit = SimpleNamespace(
        command="submit",
        session=session,
        completed=["Implemented " + packet["issue_ref"],
                   f"Codex turn tokens (input + output): {usage.get('tokens', 'unknown')}"],
        test=evidence,
        expected_checklist=checklist,
        publish=None,
    )
    if "goal_digest" in usage:
        submit.completed.append(f"Goal turns {usage['turns']} evidence {usage['goal_digest']}")
    if automatic:
        submit.authorize = automatic
        submit.adapter = adapter
        worker._save_once(folder / "tested.json", {
            "version": 1, "completed": submit.completed, "tests": evidence,
            "checkpoint": commit, "session": session, "checklist": checklist,
        })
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


def verify_checkout(folder, packet, head, takeover):
    """Only a verified handoff may start ahead of the reviewed default branch."""
    if takeover is None:
        return head
    from ..lifecycle import digest

    report = _read(folder / "report.json")
    base = takeover["base_sha"]
    require(
        head == takeover["checkpoint"] == report["checkpoint_commit"]
        and takeover["report_sha256"] == digest(report)
        and report["handoff_id"] == takeover["handoff_id"]
        and report["branch"] == packet["branch"]
        and report["issue_ref"] == packet["issue_ref"],
        "Handoff checkout changed",
    )
    root = folder / "repo"
    _git(root, "merge-base", "--is-ancestor", base, head)
    raw = _git(root, "diff", "--name-status", "-z", "--no-renames", base, head)
    fields = raw.rstrip("\0").split("\0")
    require(
        len(fields) % 2 == 0
        and set(fields[0::2]) <= {"A", "M"}
        and set(fields[1::2]) <= set(packet["scope"]),
        "Handoff outside approved scope",
    )
    return base


def _preflight(adapter, credential, args, *, store=None, expected=None, takeover=None):
    """Retry only a fresh, read-only snapshot before the terminal challenge."""
    for attempt in range(3):
        try:
            revision, key, status, packet, events = _snapshot(adapter, credential, args.device, takeover)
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
            if isinstance(exc, ReadExhausted) or not transient_read(exc) or attempt == 2:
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


def _recovery_evidence(folder, packet, adapter, credential, device, session, repo):
    """Only accept an interrupted turn before any testing or publication."""
    require(
        {p.name for p in folder.iterdir()} - {"acceptance.json"}
        == {"context.json", "packet.json", "events.jsonl", "events.stderr", "repo", "work"},
        "Unexpected session files or existing receipt. Inspect the session.",
    )
    for path in (folder, *folder.iterdir()):
        info = path.lstat()
        require(
            not path.is_symlink()
            and not (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
            and (
                path.is_dir()
                if path in (folder, folder / "repo", folder / "work")
                else path.is_file() and info.st_nlink == 1
            ),
            "Unsafe session evidence",
        )
    require(
        _read(folder / "packet.json") == packet
        and _read(folder / "context.json")["schema_version"] == "1.0",
        "Session packet mismatch",
    )
    actor, _ = adapter._authenticate_actor(credential, device)
    adapter._load_session_for_actor(session, project_id=packet["project_id"], actor=actor)
    require(
        not worker._pulls(adapter, repo, packet["branch"]), "Existing PR. Inspect before recovery."
    )
    return _turn_digest(folder)


def _turn_digest(folder):
    events = folder / "events.jsonl"
    digest = hashlib.sha256(events.read_bytes()).hexdigest()
    validate_turn(events)
    require(hashlib.sha256(events.read_bytes()).hexdigest() == digest, "Model evidence changed")
    return digest


def location(project, key, assignment):
    session = "auto-" + _digest([project.lower(), *key, assignment])[:32]
    return session, Path.home() / ".madk" / "runs" / hashlib.sha256(session.encode()).hexdigest()


def stage(adapter, credential, args, *, paired=None, automatic=None):
    store = StateStore(args.state_dir, read_only=True)
    takeover = getattr(args, "takeover", None) if automatic else None
    key, packet, repo, base = _preflight(adapter, credential, args, takeover=takeover)
    tests = profile(packet, base)
    for name in packet["scope"]:
        _safe(name)
    session, folder = location(args.project_repository, key, args.assignment_id)
    root = folder / "repo"
    work = folder / "work"
    receipt = folder / "execution.json"
    execute = args.action == "execute"
    resume = execute and getattr(args, "resume_goal", False)
    restart = bool(automatic and execute and not resume and (folder / "context.json").is_file())
    use_goal = execute and (resume or getattr(args, "codex_goal", False))
    recover = args.action == "recover"

    def check_claim():
        rev, current, state, bound, events = _snapshot(adapter, credential, args.device, takeover)
        require(
            current == key
            and state == "would_claim"
            and bound == packet
            and _business(adapter, packet) == (repo, base),
            "Claim or project changed",
        )
        _verify_claim(store, key, packet, events)
        if automatic:
            automatic(packet)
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
        base_sha = verify_checkout(folder, packet, head, takeover)
        _check_tip(root, base_sha, "refs/heads/" + base)
        _check_tip(root, head, "refs/heads/" + packet["branch"])

    with store.host_lock(*key), _no_hooks():
        # Interactive preview needs its own fresh evidence. The automatic path
        # has no terminal wait and validates the claim inside the lock below.
        if not automatic:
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
        for field in ("read_first", "context_budget"):
            if field in packet:
                preview[field] = packet[field]
        if execute:
            preview["smoke_command"] = worker._smoke_command(adapter, repo, base)
            if packet.get("rework_of"):
                preview["rework_of"] = packet["rework_of"]
                feedback = adapter.load_project_config()["policies"]["lifecycle"]["feedback"]
                preview["feedback"] = feedback[packet["rework_of"]]
            if use_goal:
                goal_config = adapter.load_project_config()
                require(packet["issue_ref"] in goal_config["policies"]["lifecycle"]["tasks"],
                        "Enable managed outcomes before requesting a goal")
                preview.update(codex_goal=True, resume_goal=resume)
            if resume:
                require((folder / "goal.json").is_file() and not receipt.exists(),
                        "No unfinished goal binding")
                head = _read(folder / "context.json")["checkpoint"]
                recheck()
            elif restart:
                require(not (folder / "goal.json").exists() and not receipt.exists(),
                        "Goal was already started")
                head = _read(folder / "context.json")["checkpoint"]
                recheck()
            else:
                require(not folder.exists(), "Existing session. Inspect before recovery.")
        else:
            head = _read(folder / "context.json")["checkpoint"]
            recheck()
            changes = _changes(root, work, packet)
            expected = {
                "schema_version": "1.0",
                "session": session,
                "packet_sha256": _digest(packet),
                "checkpoint": head,
                "changes": changes,
            }
            if recover:
                digest = _recovery_evidence(
                    folder, packet, adapter, credential, args.device, session, repo
                )
                if args.confirm or args.expect:
                    require(
                        len(args.expect or []) == len(changes)
                        and {name: value.lower() for name, value in args.expect or []} == changes,
                        "Supply independent --expect FILE SHA256 for every changed file",
                    )
                expected.update(
                    schema_version="1.1", recovery="operator_verified", events_sha256=digest
                )
                preview.update(events_sha256=digest)
            else:
                saved = _read(receipt)
                if saved.get("schema_version") == "1.1":
                    expected.update(
                        schema_version="1.1",
                        recovery="operator_verified",
                        events_sha256=_turn_digest(folder),
                    )
                    preview.update(recovery="operator_verified")
                if saved.get("schema_version") == "1.2":
                    expected.update(schema_version="1.2", goal_sha256=_goal_digest(folder))
                require(saved == expected, "Execution receipt mismatch")
            preview["acceptance_checklist"] = worker._checklist(folder, packet)
            usage = _usage(folder, packet)
            preview.update(changes=changes, checkpoint=head, turn_tokens=usage.get("tokens", "unknown"))
            if "notice" in usage:
                preview["context_notice"] = usage["notice"]
        print(json.dumps(preview), flush=True)
        if not args.confirm:
            return 0
        if automatic:
            require(not recover and (use_goal or args.action == "deliver"), "Goal required")
        elif paired is None:
            _approve(args.action)
        else:
            require(not recover, "Recovery requires local review")
            paired(preview, packet, root, work)
        if not recover and not resume:
            check_test_host(tests)
        if execute:
            check_claim()
            start = SimpleNamespace(
                session=session,
                device=args.device,
                project_repository=args.project_repository,
                issue=packet["issue_ref"],
                previous_stopped=takeover is not None,
                expected_base_sha=takeover["base_sha"] if takeover else None,
                workspace=None,
                expected_packet=packet,
                expected_smoke=preview["smoke_command"],
            )
            if automatic:
                start.adapter = adapter
            started = ({"head": head, "smoke": "prior verified start"} if resume or restart
                       else worker._start(start, folder))
            head = started["head"]
            recheck()
            initial = _tree(root, checkout=True)
            if not resume and not work.exists():
                shutil.copytree(root, work, symlinks=True, ignore=shutil.ignore_patterns(".git"))
            if packet.get("rework_of"):
                sha, prior = _revision_files(adapter, packet, repo, head)
                if prior and not resume and _tree(work) == initial:
                    _host_write(work, initial, packet["scope"], prior)
                for item in prior:
                    initial[item["path"]] = hashlib.sha256(item["content"].encode()).hexdigest()
                print(json.dumps({"previous_checkpoint": sha, "restored_files": len(prior)}),
                      flush=True)
            restored = automatic and resume and (folder / "goal-result.json").is_file()
            require(_tree(work) == initial or restored, "Copy mismatch")
            if use_goal:
                from ..codex_session.goals import worker_goal

                def verify_goal():
                    recheck()
                    require(adapter.load_project_config() == goal_config, "Goal plan changed")

                proposed = worker_goal(folder, work, packet, goal_config, args.timeout,
                                       verify_goal, resume=resume,
                                       handoff=_read(folder / "report.json") if takeover else None)
            else:
                task = packet
                if packet.get("rework_of"):
                    feedback = adapter.load_project_config()["policies"]["lifecycle"]["feedback"]
                    require(feedback[packet["rework_of"]] == preview["feedback"], "Feedback changed")
                    task = dict(packet, revision_request=preview["feedback"])
                proposed = develop(work, task, args.timeout)
            if proposed is not None:
                if restored and _tree(work) != initial:
                    # A crash after applying a completed response must not grant
                    # permission to replace unrelated edits or rerun the Goal.
                    with tempfile.TemporaryDirectory(dir=folder) as tmp:
                        sample = Path(tmp) / "sample"
                        shutil.copytree(root, sample, ignore=shutil.ignore_patterns(".git"))
                        if packet.get("rework_of") and prior:
                            _host_write(sample, _tree(sample), packet["scope"], prior)
                        _host_write(sample, initial, packet["scope"], proposed)
                        require(_tree(work) == _tree(sample), "Unverified interrupted edits")
                else:
                    _host_write(work, initial, packet["scope"], proposed)
                print(
                    json.dumps({"status": "host_files_verified", "count": len(proposed)}),
                    flush=True,
                )
            recheck()
            require(_tree(work) != initial, "Rework needs an actual correction")
            changes = _changes(root, work, packet)
            result = {
                "schema_version": "1.0",
                "session": session,
                "packet_sha256": _digest(packet),
                "checkpoint": head,
                "changes": changes,
            }
            if use_goal:
                result.update(schema_version="1.2", goal_sha256=_goal_digest(folder))
            worker._save_once(receipt, result)
            result = dict(
                result,
                status="local_changes_ready_for_review",
                smoke=started["smoke"],
                workspace=str(work),
                checklist_path=str(folder / "acceptance.json"),
            )
        else:
            if not automatic:
                recheck()
            require(
                worker._checklist(folder, packet) == preview["acceptance_checklist"],
                "Acceptance checklist changed during approval",
            )
            require(changes == _changes(root, work, packet), "Files changed during approval")
            require(usage == _usage(folder, packet), "Usage evidence changed during approval")
            if recover:
                require(
                    _recovery_evidence(
                        folder, packet, adapter, credential, args.device, session, repo
                    )
                    == digest,
                    "Execution evidence changed during approval",
                )
                require(changes == _changes(root, work, packet), "Files changed during recovery")
                with receipt.open("x", encoding="utf-8") as out:
                    json.dump(expected, out, indent=2)
                result = dict(expected, status="execution_receipt_recovered", published=False)
            else:
                require(_read(receipt) == expected, "Receipt changed during approval")
                if "events_sha256" in expected:
                    require(
                        _turn_digest(folder) == expected["events_sha256"], "Model evidence changed"
                    )
                result = _publish(
                    folder, packet, session, head, changes, tests, args.timeout, recheck, usage,
                    preview["acceptance_checklist"], automatic=automatic, adapter=adapter,
                    base_sha=takeover["base_sha"] if takeover else None,
                )
        print(json.dumps(result), flush=True)
        return 0
