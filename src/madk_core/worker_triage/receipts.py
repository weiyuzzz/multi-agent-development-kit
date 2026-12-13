"""Read historical receipt hints without treating them as current assignment state."""

import re
import sqlite3
from contextlib import closing
from datetime import datetime

from madk_core.assignment_inbox.identity import SHARED, scope
from madk_core.assignment_inbox.team import ISSUES, PROJECT
from madk_core.receipt_observer import REASONS, observe

MISSING = "回执缺失"
REVIEW = "回执待核"
DELIVERED = "缓存交付声明 · 版本及释放待核"
BLOCKED = "缓存阻塞声明 · 版本待核"


def _has_changes(root, item):
    # The observer has no per-report assignment version. Known edits can
    # invalidate a hint, but a recent database write cannot establish freshness.
    path = root / "inbox.sqlite3"
    if not path.is_file() or path.is_symlink():
        return True
    with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)) as db:
        versions = db.execute(
            "SELECT updated,task FROM history WHERE id=?", (item["comment_id"],)
        ).fetchall()
    return versions != [(item["updated_at"], item["task_id"])]


def receipt_label(directory, worker, issue, item):
    identifier = item["comment_id"]
    try:
        root = scope(directory, SHARED, issue, worker, ISSUES) / PROJECT / SHARED / str(issue)
        path = root / "receipt-observer-v1.sqlite3"
        if not path.exists():
            return MISSING
        if path.is_symlink() or not path.is_file():
            return REVIEW
        before = path.stat()
        report = observe(directory, worker, issue, identifier, live=False)
        if (
            report["worker_id"] != worker
            or report["issue"] != issue
            or report["assignment_comment_id"] != identifier
            or report["source"] != "cache"
            or report["execution_authorized"]
            or report["release_verified"]
        ):
            return REVIEW
        if report["status"] != "observed":
            if report["reason"] == REASONS["missing"]:
                return MISSING
            if report["reason"] == REASONS["cache"]:
                with closing(
                    sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)
                ) as db:
                    if not db.execute("SELECT 1 FROM reports WHERE id=?", (identifier,)).fetchone():
                        return MISSING
            return REVIEW
        if "-F" in item["task_id"] or _has_changes(root, item):
            return REVIEW
        after = path.stat()
        if (before.st_ino, before.st_mtime_ns) != (after.st_ino, after.st_mtime_ns):
            return REVIEW
        if after.st_mtime < datetime.fromisoformat(item["updated_at"]).timestamp():
            return REVIEW
        events = report["receipts"]
        ids = [event["comment_id"] for event in events]
        if not ids or ids != sorted(set(ids)) or ids[0] <= identifier:
            return REVIEW
        groups = [event["statements"] for event in events]
        if groups in (
            [["ACCEPTED"], ["DELIVERED", "STOPPED"]],
            [["ACCEPTED"], ["DELIVERED"], ["STOPPED"]],
        ) and (
            type(events[1].get("pr")) is int
            and events[1]["pr"] > 0
            and re.fullmatch("[a-f0-9]{40}", events[1].get("sha", ""))
            and all("pr" not in event for event in events if event is not events[1])
        ):
            return DELIVERED
        if groups[0] == ["ACCEPTED"]:
            groups = groups[1:]
        if groups in (
            [["BLOCKED"]],
            [["BLOCKED", "STOPPED"]],
            [["BLOCKED"], ["STOPPED"]],
        ) and not any("pr" in event for event in events):
            return BLOCKED
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, OverflowError):
        return REVIEW
    return REVIEW
