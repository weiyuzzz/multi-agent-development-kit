"""Foreground, read-only discovery of project ownership events."""

import hashlib
import json
import re
import sqlite3
import sys
import time
from contextlib import closing

from .errors import PolicyViolation
from .github_adapter import GitHubProjectAdapter, _validate_id
from .issue_ref import validate_issue_ref

_CREATED = "assignment.created"
_REPORTS = {"assignment.delivered", "assignment.handed_off"}


def _digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def _notifications(events, start, identity, config):
    """Correlate reports with the original dispatch, including before the cursor."""
    leader = config["leader"]["agent_id"]
    allowed = {repo["full_name"].casefold() for repo in config["repositories"]}
    assignments = {}
    pending = {}
    notices = []
    seen = set()
    for index, event in enumerate(events):
        if event["project_id"] != identity["project_id"] or event["event_id"] in seen:
            raise PolicyViolation("Conflicting project history")
        seen.add(event["event_id"])
        kind = event["event_type"]
        if kind not in _REPORTS and kind != _CREATED:
            continue
        key = event["aggregate_id"]
        _validate_id(key, "assignment")
        payload = event["payload"]
        issue = validate_issue_ref(payload["issue_ref"])
        if event["aggregate_type"] != "assignment":
            raise PolicyViolation("Wrong aggregate")
        notice = {"event_type": kind, "assignment_id": key, "issue_ref": issue}
        if kind == _CREATED:
            if key in assignments:
                raise PolicyViolation("Duplicate assignment")
            worker = payload.get("preferred_worker_agent_id")
            assignments[key] = (worker, issue)
            if (
                index >= start
                and not identity["is_leader"]
                and worker == identity["agent_id"]
                and event["actor_id"] == leader
                and issue.split("#")[0].casefold() in allowed
            ):
                mode = payload["assignment_type"]
                if mode not in ("active", "reserved"):
                    raise PolicyViolation("Invalid assignment type")
                pending[key] = dict(notice, assignment_type=mode)
        else:
            if assignments.get(key) != (event["actor_id"], issue):
                raise PolicyViolation("Unmatched report")
            pending.pop(key, None)
            if (
                index >= start
                and identity["is_leader"]
                and issue.split("#")[0].casefold() in allowed
            ):
                _validate_id(event["actor_id"], "worker")
                notices.append(dict(notice, worker=event["actor_id"], **_summary(kind, payload)))
    return notices if identity["is_leader"] else list(pending.values())


def _summary(kind, payload):
    """Bounded Leader summary fields; malformed values are dropped, never echoed raw."""
    out = {}
    checkpoint = payload.get("checkpoint_commit")
    if isinstance(checkpoint, str) and re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", checkpoint):
        out["checkpoint_commit"] = checkpoint
    if kind == "assignment.delivered":
        pr = payload.get("pr_url")
        if isinstance(pr, str) and re.fullmatch(
            r"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/pull/[0-9]+", pr
        ):
            out["pr_url"] = pr
    else:
        for field in ("handoff_id", "branch"):
            value = payload.get(field)
            if isinstance(value, str) and 0 < len(value) <= 200 and all(
                ord(c) >= 32 for c in value
            ):
                out[field] = value
    return out


def poll_once(adapter, credential, cache, emit, *, device=None, limit=10):
    """Pin one remote revision. Commit the local cursor only after output succeeds."""
    repo = adapter.project_repository
    revision = adapter.client.get_json(f"/repos/{repo}/commits/HEAD")["sha"]
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise PolicyViolation("Invalid revision")
    pinned = GitHubProjectAdapter(adapter.client, repo, project_branch=revision)
    identity = pinned.check_identity(credential, device)
    config = pinned.load_project_config()
    events = pinned.read_events()
    if adapter.check_identity(credential, device) != identity:
        raise PolicyViolation("Identity changed")
    scope = _digest([repo.casefold(), identity])
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(cache / "dispatch-v1.sqlite3")) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE IF NOT EXISTS cursors (scope TEXT PRIMARY KEY, n INTEGER, sha TEXT)"
        )
        previous = db.execute("SELECT n,sha FROM cursors WHERE scope=?", (scope,)).fetchone()
        start = 0
        if previous:
            start, digest = previous
            if not 0 <= start <= len(events) or _digest(events[:start]) != digest:
                raise PolicyViolation("Event history changed")
        if not 1 <= limit <= 50:
            raise PolicyViolation("Use a limit of 1-50 notifications")
        notices = _notifications(events, start, identity, config)
        truncated = max(0, len(notices) - limit)
        notices = notices[:limit]
        emit(
            {
                "project_id": identity["project_id"],
                "role": "leader" if identity["is_leader"] else "worker",
                "revision": revision,
                "initial": previous is None,
                "notifications": notices,
                "prompt": (
                    "发现交付或交接事件，请核对报告、提交和停工记录。"
                    if identity["is_leader"]
                    else "发现派单，请核对原始 Packet、当前授权和执行位。预留不可直接执行。"
                )
                if notices
                else None,
                "truncated": truncated,
                "execution_authorized": False,
            }
        )
        db.execute(
            "INSERT OR REPLACE INTO cursors VALUES (?, ?, ?)",
            (scope, len(events), _digest(events)),
        )


def watch(adapter, credential, args):
    if not 1 <= args.rounds <= 30 or not 60 <= args.interval <= 3600:
        raise PolicyViolation("Use 1–30 rounds and a 60–3600 second interval")
    if not 1 <= getattr(args, "limit", 10) <= 50:
        raise PolicyViolation("Use a limit of 1-50 notifications")
    if not credential or adapter.project_branch or adapter.agents_path or adapter.config_path:
        raise PolicyViolation("Polling requires an Agent credential and default project paths")

    def emit(result):
        print(json.dumps(result, ensure_ascii=not sys.stdout.isatty()), flush=True)

    for index in range(args.rounds):
        if index:
            time.sleep(args.interval)
        try:
            poll_once(adapter, credential, args.cache_dir, emit, device=args.device,
                          limit=getattr(args, "limit", 10))
        except Exception:  # noqa: BLE001 - never print remote data, paths or credentials
            raise PolicyViolation(
                "Poll failed. Check identity, event history and local cursor before retrying."
            ) from None
    return 0
