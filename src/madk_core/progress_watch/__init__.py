"""Bounded foreground refreshes of the public progress cache."""

import math
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path

from ..public_progress import progress
from ..public_progress.snapshot import read_snapshot

MIN_INTERVAL = 120
ERRORS = frozenset(
    {
        "invalid_request",
        "rate_limited",
        "http_error",
        "incomplete_response",
        "bad_pagination",
        "inconsistent_pages",
        "dns_error",
        "timeout",
        "tls_error",
        "network_error",
        "invalid_response",
        "busy",
        "unconfirmed",
        "cache_error",
        "interrupted",
    }
)


class Busy(Exception):
    pass


@contextmanager
def _watch_lock(root):
    lock = root / "watch.db"
    if root.is_symlink() or lock.is_symlink():
        raise OSError("cache_error")
    root.mkdir(parents=True, exist_ok=True)
    # An OS-backed SQLite lock disappears after exit, including forced termination.
    with closing(sqlite3.connect(lock, timeout=0)) as db:
        try:
            db.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode == sqlite3.SQLITE_BUSY:
                raise Busy from None
            raise
        yield


def _line(cycle, snapshot, error=None):
    error = error or snapshot.get("error_code")
    return {
        "cycle": cycle,
        "reported_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "observed_at": snapshot.get("observed_at"),
        "last_attempt_at": snapshot.get("last_attempt_at"),
        "issue_count": snapshot.get("issue_count"),
        "pr_count": snapshot.get("pr_count"),
        "status": snapshot.get("status", "unknown"),
        "error_code": error if error in ERRORS or error is None else "cache_error",
    }


def watch(cache_dir: Path, *, emit, live=False, cycles=1, interval=MIN_INTERVAL, wait=time.sleep):
    """Return 0 for a successful final refresh, 1 for an error or 130 for Ctrl+C."""
    if type(cycles) is not int or not 1 <= cycles <= 3:
        raise ValueError("cycles must be between 1 and 3")
    if not math.isfinite(interval) or interval < MIN_INTERVAL:
        raise ValueError("interval must be finite and at least 120 seconds")
    if not live and cycles != 1:
        raise ValueError("multiple cycles require --live")

    root = Path(cache_dir)
    cycle = 0
    try:
        if not live:
            row = _line(1, read_snapshot(root))
            emit(row)
            return int(row["error_code"] is not None)
        with _watch_lock(root):
            for cycle in range(1, cycles + 1):
                result = progress(root, live=True)
                # Re-read through the existing strict, read-only snapshot interface.
                snapshot = read_snapshot(root)
                error = result["error_code"] or snapshot["error_code"]
                if not error and (not snapshot["complete"] or snapshot["status"] != "fresh"):
                    error = "unconfirmed"
                row = _line(cycle, snapshot, error)
                emit(row)
                if error in {"rate_limited", "busy", "cache_error"}:
                    return 1
                if cycle < cycles:
                    wait(interval)
            return int(row["error_code"] is not None)
    except KeyboardInterrupt:
        emit(_line(cycle, read_snapshot(root), "interrupted"))
        return 130
    except Busy:
        emit(_line(cycle, read_snapshot(root), "busy"))
        return 1
    except (OSError, sqlite3.Error):
        emit(_line(cycle, {}, "cache_error"))
        return 1
