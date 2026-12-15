"""Publish and consume bounded Host observations through a trusted sync directory."""

import argparse
import hashlib
import json
import os
import re
import sqlite3
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

from ..heartbeat import freshness, unix_utc, valid_deadline
from ..worker_host.store import HostControl, StateStore

_FIELDS = ("heartbeat_at", "observed_at", "stale_after_seconds", "online_status")


def report_path(directory, project, agent):
    for key in (project, agent):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", key):
            raise ValueError("Invalid project or agent")
    digest = hashlib.sha256(f"{project}/{agent}".encode()).hexdigest()
    return directory / f"madk-heartbeat-{digest}.json"


def publish(store, directory, project, agent):
    target = report_path(directory, project, agent)
    status = HostControl(store, project, agent).status()
    report = {"version": 1, "project": project, "worker": agent}
    report.update({k: status[k] for k in _FIELDS})
    payload = json.dumps(report, allow_nan=False).encode()
    with NamedTemporaryFile(dir=directory, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(payload)
        except (TypeError, ValueError, OSError):
            stream.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def observation(directory, project, agent, now):
    """Ignore invalid, foreign or missing reports. Never infer lease ownership."""
    try:
        path = report_path(directory, project, agent)
        if path.is_symlink() or not path.is_file():
            return None
        with path.open("rb") as stream:
            raw = stream.read(4097)
        if len(raw) > 4096:
            return None
        item = json.loads(raw)
        if (
            type(item) is not dict
            or set(item) != {"version", "project", "worker", *_FIELDS}
            or type(item["version"]) is not int
            or item["version"] != 1
            or item["project"] != project
            or item["worker"] != agent
        ):
            return None
        beat = unix_utc(item["heartbeat_at"])
        observed = unix_utc(item["observed_at"])
        limit = item["stale_after_seconds"]
        state = item["online_status"]
        if not beat or not valid_deadline(limit) or state not in ("online", "unknown", "stopped"):
            return None
        age = freshness(beat, observed, now, min(limit, 300))
        if age == "unknown":
            return None
        availability = "unknown"
        if age == "fresh":
            availability = {"online": "online", "stopped": "offline", "unknown": "unknown"}[state]
        return {
            "heartbeat_at": beat.isoformat(),
            "heartbeat_observed_at": observed.isoformat(),
            "availability": availability,
            "freshness": age,
            "heartbeat_source": "synced",
            "stale_after_seconds": min(limit, 300),
        }
    except (OSError, ValueError, RecursionError, OverflowError):
        return None


def with_reports(snapshot, directory):
    # Match HostControl and the local reader when one Windows tick rounds up.
    now = unix_utc(time.time())
    workers = []
    for row in snapshot["workers"]:
        remote = observation(directory, snapshot["project_id"], row["agent_id"], now)
        if remote and not row.get("heartbeat_at"):
            row = dict(row, **remote)
        workers.append(row)
    return dict(snapshot, workers=workers)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host-state-dir", required=True, type=Path)
    parser.add_argument("--heartbeat-dir", required=True, type=Path)
    parser.add_argument("--project", required=True)
    parser.add_argument("--agent", required=True)
    parser.add_argument("--watch", action="store_true", help="Repeat every 3 seconds")
    args = parser.parse_args()
    try:
        store = StateStore(args.host_state_dir, read_only=True)
        while True:
            publish(store, args.heartbeat_dir, args.project, args.agent)
            if not args.watch:
                break
            time.sleep(3)
    except KeyboardInterrupt:
        return
    except (OSError, ValueError, sqlite3.Error):
        parser.error("Cannot read Host state or publish observation")


if __name__ == "__main__":
    main()
