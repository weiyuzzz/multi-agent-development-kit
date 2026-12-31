"""Read-only attribution for an already authorized, single-project workbench."""

import json
import re
from collections import Counter
from datetime import UTC, datetime, timedelta

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
_ISSUE = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+#[1-9][0-9]*")
# fromisoformat also accepts compact dates and normalizes invalid offset minutes.
# Every verified timestamp is consumed by Date.parse in the workbench.
_OBSERVED_AT = re.compile(
    r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)",
    re.ASCII | re.IGNORECASE,
)
_FIELDS = {
    "agent_id",
    "assignment_id",
    "issue_ref",
    "session_id",
    "device_id",
    "thread_id",
    "relation",
    "previous_session_id",
    "observed_at",
}


def _unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Duplicate trace field")
    return dict(pairs)


def _load(path, data, repository):
    if not path:
        return []
    if path.is_symlink() or not path.is_file():
        raise ValueError
    with path.open("rb") as file:
        raw = file.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ValueError
    doc = json.loads(raw.decode("utf8"), object_pairs_hook=_unique)
    if (
        type(doc) is not dict
        or set(doc) != {"version", "repository", "project_id", "revision", "links"}
        or type(doc["version"]) is not int
        or doc["version"] != 1
        or doc["repository"] != repository
        or doc["project_id"] != data["project_id"]
        or doc["revision"] != data["revision"]
        or not re.fullmatch(r"[0-9a-f]{40}", doc["revision"])
        or type(doc["links"]) is not list
        or len(doc["links"]) > 4000
    ):
        raise ValueError
    return doc["links"]


def _time(value):
    if type(value) is not str or not _OBSERVED_AT.fullmatch(value):
        raise ValueError
    return datetime.fromisoformat(value.upper()).astimezone(UTC)


def _links(records, tasks, sessions, now):
    # Every additional session must reach a verified root in the very same assignment.
    links = {}
    for item in records:
        if type(item) is not dict or set(item) != _FIELDS:
            raise ValueError
        for field in ("agent_id", "assignment_id", "session_id", "device_id", "thread_id"):
            if not _ID.fullmatch(item[field]):
                raise ValueError
        task, sid, previous = item["assignment_id"], item["session_id"], item["previous_session_id"]
        source = tasks[task]
        if (
            item["agent_id"] != source["agent_id"]
            or item["issue_ref"] != source["issue_ref"]
            or sessions[sid]["agent_id"] != item["agent_id"]
            or (task, sid) in links
            or sessions[sid].get("assignment_id") not in (None, task)
            or _time(item["observed_at"]) > now
        ):
            raise ValueError
        if item["relation"] == "root":
            if previous is not None or sid != source["session_id"]:
                raise ValueError
        elif item["relation"] not in ("resume", "child") or not _ID.fullmatch(previous):
            raise ValueError
        links[task, sid] = item
    verified = set()
    for origin in links:
        key = origin
        seen = set()
        while key not in verified:
            if key in seen:
                raise ValueError
            seen.add(key)
            row = links[key]
            parent = row["previous_session_id"]
            if parent is None:
                break
            key = (key[0], parent)
            if _time(links[key]["observed_at"]) > _time(row["observed_at"]):
                raise ValueError
        verified.update(seen)
    return links


def _activity(task, session, link, now):
    # An activity sample cannot reactivate a completed session or release a lease.
    if session["status"] == "ended" or session.get("control_status") == "stopped":
        return "ended"
    # A reused conversation can now be active on a different assignment.
    if task.get("lease_status") == "released":
        return "unknown"
    if session["status"] == "waiting_input":
        return "waiting_input"
    if not link:
        return "unknown"
    if now - _time(link["observed_at"]) >= timedelta(minutes=5):
        return "disconnected"
    return "running" if session["status"] == "active" else "unknown"


def trace(data, repository, path=None, *, now=None):
    """Only accept host-controlled input. Never expose a native thread identifier."""
    now = now or datetime.now(UTC)
    project = data["project_id"]

    def scoped(table, field):
        rows = data[table]
        result = {row[field]: row for row in rows}
        if len(result) != len(rows) or any(r.get("project_id", project) != project for r in rows):
            raise ValueError("Inconsistent project")
        return result

    sessions = scoped("sessions", "session_id")
    tasks = scoped("assignments", "assignment_id")
    if any(not _ISSUE.fullmatch(t["issue_ref"]) for t in tasks.values()):
        raise ValueError("Incomplete issue reference")
    try:
        links = _links(_load(path, data, repository), tasks, sessions, now)
        evidence = "verified" if path else "absent"
    except (ValueError, KeyError, OSError, TypeError, RecursionError, OverflowError):
        links, evidence = {}, "rejected"

    threads = {}
    rows = []
    seen = set()
    uses = Counter(
        thread for _, thread in {(aid, row["thread_id"]) for (aid, _), row in links.items()}
    )
    grouped = {}
    for key, item in links.items():
        grouped.setdefault(key[0], {})[key[1]] = item
    for aid, task in sorted(tasks.items()):
        root = task["session_id"]
        candidates = grouped.get(aid, {})
        if not candidates and root in sessions:
            row = sessions[root]
            if row["agent_id"] == task["agent_id"] and row.get("assignment_id") in (None, aid):
                candidates = {root: None}
        for sid, item in candidates.items():
            seen.add(sid)
            native = item["thread_id"] if item else None
            rows.append(
                {
                    "assignment_id": aid,
                    "session_id": sid,
                    "activity": _activity(task, sessions[sid], item, now),
                    "device_id": item["device_id"] if item else None,
                    "thread": threads.setdefault(native, len(threads) + 1) if native else None,
                    "shared": bool(native and uses[native] > 1),
                    "relation": item["relation"] if item else "root",
                    "previous_session_id": item["previous_session_id"] if item else None,
                    "observed_at": item["observed_at"].upper() if item else None,
                }
            )
    return {
        "project_id": project,
        "repository": repository,
        "revision": data["revision"],
        "evidence": evidence,
        "rows": rows,
        "attempts": len(tasks),
        "sessions": len(seen),
        "unassigned": len(sessions) - len(seen),
        "threads": len(threads),
    }
