"""Read local Host status at query time. No dependency on the Host package."""

import re
from datetime import UTC, datetime


def _seconds(value):
    if type(value) in (int, float) and 0 <= value < 253402300800:
        try:
            return datetime.fromtimestamp(value, UTC)
        except (OverflowError, OSError, ValueError):
            return None
    return None


def _iso(value):
    return value.isoformat().replace("+00:00", "Z") if value else None


def _task(task):
    if task is None:
        return None
    identity = task["task_id"]
    run = task["run_id"]
    if type(identity) is not str or not re.fullmatch("[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", identity):
        raise ValueError
    if type(run) is not str or not re.fullmatch("[0-9a-f]{64}", run):
        raise ValueError
    return {"task_id": identity, "run_id": run}


def host_fields(row, now):
    """Check a bound Host observation and expose only display fields."""
    host = row["host"]
    if (
        type(host) is not dict
        or host["project"] != row["project_id"]
        or host["worker"] != row["agent_id"]
    ):
        raise ValueError
    status = host["online_status"]
    state = host["execution_state"]
    if status not in ("online", "unknown", "stopped") or state not in (
        "idle",
        "checking",
        "running",
        "retrying",
        "blocked",
        "unknown",
        "checkpointed",
    ):
        raise ValueError
    if type(host["accepting"]) is not bool or type(host["stop_requested"]) is not bool:
        raise ValueError

    beat = _seconds(host.get("heartbeat_at"))
    observed = _seconds(host.get("observed_at"))
    limit = host.get("stale_after_seconds")
    if type(limit) not in (float, int) or not 0 < limit < float("inf"):
        limit = None
    freshness = "unknown"
    version = host.get("schema_version")
    if (
        type(version) is int
        and version == 2
        and beat
        and observed
        and beat <= observed <= now
        and limit is not None
    ):
        freshness = "stale" if (now - beat).total_seconds() > limit else "fresh"

    availability = "unknown"
    if status == "stopped":
        availability = "offline"
    elif status == "online" and freshness == "fresh":
        availability = "online"
    return {
        "heartbeat_at": _iso(beat),
        "freshness": freshness,
        "availability": availability,
        "host": {
            "observed_at": _iso(observed),
            "stale_after_seconds": limit,
            "online_status": status,
            "accepting": host["accepting"],
            "stop_requested": host["stop_requested"],
            "execution_state": state,
            "current": _task(host.get("current")),
            "reserved": _task(host.get("reserved")),
        },
    }
