"""Append-only JSONL event storage for a checked-out Project MADK repository.

GitHub remains the durable authority. A push conflict between checkouts must be
resolved by fetching the latest branch, replaying/reconciling events, and retrying;
this local file lock only serializes writers in one working copy.
"""

from __future__ import annotations

import json
import os
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .errors import ConflictError

_LOCAL_LOCKS: dict[str, threading.Lock] = {}
_LOCAL_LOCKS_GUARD = threading.Lock()


@contextmanager
def _process_lock(lock_path: Path) -> Iterator[None]:
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with _LOCAL_LOCKS_GUARD:
        lock = _LOCAL_LOCKS.setdefault(str(lock_path.resolve()), threading.Lock())
    with lock:
        with lock_path.open("a+b") as handle:
            if os.name == "nt":
                import msvcrt

                if os.fstat(handle.fileno()).st_size == 0:
                    handle.write(b"0")
                    handle.flush()
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
                try:
                    yield
                finally:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


class JsonlEventStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.lock_path = self.path.with_suffix(self.path.suffix + ".lock")

    def read_all(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        events: list[dict[str, Any]] = []
        with self.path.open("r", encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, start=1):
                if not line.strip():
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"Invalid JSONL at line {line_number}: {exc}") from exc
                if not isinstance(event, dict):
                    raise ValueError(f"Event at line {line_number} must be a JSON object")
                events.append(event)
        return events

    @property
    def revision(self) -> int:
        return len(self.read_all())

    def append(self, event: dict[str, Any], *, expected_revision: int | None = None) -> int:
        required = {"event_id", "event_type", "project_id", "idempotency_key", "schema_version"}
        missing = required - event.keys()
        if missing:
            raise ValueError(f"Event missing required fields: {', '.join(sorted(missing))}")

        self.path.parent.mkdir(parents=True, exist_ok=True)
        with _process_lock(self.lock_path):
            existing = self.read_all()
            if any(item.get("idempotency_key") == event["idempotency_key"] for item in existing):
                return len(existing)
            if any(item.get("event_id") == event["event_id"] for item in existing):
                raise ConflictError(f"Duplicate event_id: {event['event_id']}")
            current_revision = len(existing)
            if expected_revision is not None and expected_revision != current_revision:
                raise ConflictError(
                    f"Expected event revision {expected_revision}, current revision is {current_revision}"
                )
            with self.path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            return current_revision + 1

    def write_snapshot(self, path: str | Path, snapshot: dict[str, Any]) -> None:
        """Write a rebuildable projection atomically; never treat it as event authority."""
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_name(target.name + ".tmp")
        with _process_lock(self.lock_path):
            with temp.open("w", encoding="utf-8", newline="\n") as handle:
                json.dump(snapshot, handle, ensure_ascii=False, indent=2, sort_keys=True)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp, target)
