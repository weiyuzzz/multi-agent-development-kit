"""Offline v1 monitoring queries over synthetic JSON snapshots."""

import re
from datetime import datetime, timedelta

from madk_core.enums import AssignmentStatus, LeaseStatus, MembershipStatus, SessionStatus

from .host import host_fields

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
_ISSUE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*#[1-9][0-9]*")


def _valid(value):
    return type(value) is str and _ID.fullmatch(value)


def _id(value):
    if not _valid(value):
        raise ValueError
    return value


def _utc(value):
    if type(value) is not str or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z", value
    ):
        raise ValueError
    return datetime.fromisoformat(value)


def _worker(row, now):
    quota = row.get("quota_remaining_percent", "unknown")
    if quota != "unknown" and (type(quota) is not int or not 0 <= quota <= 100):
        raise ValueError
    if "host" in row:
        beat = host_fields(row, now)
    else:
        beat = _heartbeat(row, now)
        availability = row.get("availability", "unknown")
        if availability not in ("online", "offline", "unknown"):
            raise ValueError
        beat["availability"] = availability if beat["freshness"] == "fresh" else "unknown"
    current = row.get("assignment_id")
    return dict(
        **beat,
        assignment_id=None if current is None else _id(current),
        membership=MembershipStatus(row["membership"]).value,
        quota_remaining_percent=quota,
    )


def _assignment(row, now):
    issue = row["issue_ref"]
    if type(issue) is not str or not _ISSUE.fullmatch(issue):
        raise ValueError
    lease = row.get("lease_status", "unknown")
    session = row.get("session_id")
    return {
        "issue_ref": issue,
        "agent_id": _id(row["agent_id"]),
        "session_id": None if session is None else _id(session),
        "status": AssignmentStatus(row["status"]).value,
        "lease_status": "unknown" if lease == "unknown" else LeaseStatus(lease).value,
    }


def _heartbeat(row, now):
    heartbeat = row.get("heartbeat_at")
    freshness = "unknown"
    if heartbeat is not None:
        age = now - _utc(heartbeat)
        if age < timedelta():
            raise ValueError
        freshness = "stale" if age >= timedelta(minutes=5) else "fresh"
    return {"heartbeat_at": heartbeat, "freshness": freshness}


def _session(row, now):
    control = row.get("control_status", "unknown")
    if control not in ("unknown", "running", "pause_requested", "stopped"):
        raise ValueError
    assignment = row.get("assignment_id")
    return dict(
        agent_id=_id(row["agent_id"]),
        assignment_id=None if assignment is None else _id(assignment),
        status=SessionStatus(row["status"]).value,
        **_heartbeat(row, now),
        control_status=control,
    )


_TABLES = {
    "projects": ("project_id", lambda row, now: {}),
    "workers": ("agent_id", _worker),
    "assignments": ("assignment_id", _assignment),
    "sessions": ("session_id", _session),
}


def _index(snapshot, table, project, now):
    key, project_fields = _TABLES[table]
    records = {}
    rows = snapshot.get(table, [])
    if type(rows) is not list:
        raise ValueError
    for row in rows:
        if type(row) is not dict or row.get("project_id") != project:
            continue
        identity = _id(row[key])
        item = {"project_id": project, key: identity, **project_fields(row, now)}
        if records.setdefault(identity, item) != item:
            raise _Conflict
    return records


class _Conflict(Exception):
    pass


def _error(code):
    return {"schema_version": "1.0", "error": code}


def query(snapshot, project_id, resource, *, as_of, authorized_projects=None, detail_id=None):
    """Read one project at a fixed UTC instant. Scope must come from the caller."""
    if (
        type(authorized_projects) not in (set, frozenset)
        or not _valid(project_id)
        or not all(map(_valid, authorized_projects))
        or project_id not in authorized_projects
    ):
        return _error("forbidden")
    if resource not in ("summary", "workers", "assignments", "sessions") or (
        detail_id is not None
        and (resource not in ("assignments", "sessions") or not _valid(detail_id))
    ):
        return _error("invalid_request")
    try:
        now = _utc(as_of)
    except ValueError:
        return _error("invalid_request")
    try:
        if type(snapshot) is not dict:
            raise ValueError
        if not _index(snapshot, "projects", project_id, now):
            return _error("not_found")
        if resource == "summary":
            data = {
                table: len(_index(snapshot, table, project_id, now))
                for table in ("workers", "assignments", "sessions")
            }
        else:
            records = _index(snapshot, resource, project_id, now)
            if detail_id is None:
                data = [records[key] for key in sorted(records)]
            elif detail_id in records:
                data = records[detail_id]
            else:
                return _error("not_found")
    except _Conflict:
        return _error("conflict")
    except (KeyError, ValueError, TypeError):
        return _error("invalid_snapshot")
    return {
        "schema_version": "1.0",
        "project_id": project_id,
        "as_of": as_of,
        "resource": resource,
        "data": data,
    }
