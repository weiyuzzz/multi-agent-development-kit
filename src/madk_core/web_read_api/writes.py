"""Opt-in loopback write operations: dispatch pause/resume and quota recording.

Disabled unless the host explicitly passes a WriteOps instance to serve().
Every attempt is appended to an audit log; credentials never enter the log.
"""

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
MAX_BODY = 4096


class WriteOps:
    """Host-owned write callbacks plus an append-only audit log.

    set_paused(project_id, paused) -> bool: persist dispatch pause state.
    record_quota(project_id, fields) -> str: persist one quota observation,
    returning its observation id. Either may be None to disable that route.
    """

    def __init__(self, *, audit_path: Path, set_paused=None, record_quota=None, clock=None):
        self._audit_path = Path(audit_path)
        self._set_paused = set_paused
        self._record_quota = record_quota
        self._clock = clock or (lambda: datetime.now(UTC))
        self._lock = Lock()

    def _audit(self, subject, project_id, action, ok, detail=None):
        entry = {
            "at": self._clock().isoformat().replace("+00:00", "Z"),
            "subject": subject,
            "project_id": project_id,
            "action": action,
            "ok": ok,
        }
        if detail:
            entry["detail"] = detail
        with self._lock:
            self._audit_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self._audit_path, "a", encoding="utf-8") as stream:
                stream.write(json.dumps(entry, sort_keys=True) + "\n")

    def dispatch_pause(self, subject, project_id, paused: bool):
        if self._set_paused is None:
            return None
        try:
            result = bool(self._set_paused(project_id, paused))
        except Exception:  # noqa: BLE001 - host errors must not leak details
            result = False
        self._audit(subject, project_id, "dispatch.pause" if paused else "dispatch.resume", result)
        if not result:
            return None
        return {"schema_version": "1.0", "project_id": project_id, "paused": paused}

    def quota(self, subject, project_id, body):
        if self._record_quota is None or not _valid_quota(body):
            self._audit(subject, project_id, "quota.record", False)
            return None
        try:
            observation_id = self._record_quota(project_id, body)
        except Exception:  # noqa: BLE001
            observation_id = None
        ok = isinstance(observation_id, str) and bool(_ID.fullmatch(observation_id))
        self._audit(subject, project_id, "quota.record", ok)
        if not ok:
            return None
        return {
            "schema_version": "1.0",
            "project_id": project_id,
            "observation_id": observation_id,
        }


def _valid_quota(body) -> bool:
    if type(body) is not dict or set(body) != {
        "account_id",
        "remaining",
        "reset_at",
        "source",
        "session_id",
    }:
        return False
    remaining = body["remaining"]
    return (
        all(
            isinstance(body[k], str) and _ID.fullmatch(body[k])
            for k in ("account_id", "source", "session_id")
        )
        and isinstance(body["reset_at"], str)
        and 0 < len(body["reset_at"]) <= 64
        and type(remaining) in (int, float)
        and 0 <= remaining <= 100
    )


def parse_body(raw: bytes):
    if not raw or len(raw) > MAX_BODY:
        return None
    try:
        body = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return None
    return body if type(body) is dict else None
