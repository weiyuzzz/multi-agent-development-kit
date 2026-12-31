"""Local, explicit GSD phase intervals. No estimation from Git history."""

import argparse
import json
import re
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path

PHASES = ("research", "code", "test", "rework", "approval")
REASONS = ("defect", "integration", "test", "environment", "scope")
DDL = """
CREATE TABLE IF NOT EXISTS intervals(
    id INTEGER PRIMARY KEY,
    task TEXT NOT NULL,
    phase TEXT NOT NULL CHECK (phase IN ('research','code','test','rework','approval')),
    reason TEXT,
    started_ms INTEGER NOT NULL,
    ended_ms INTEGER CHECK (ended_ms >= started_ms),
    discarded INTEGER NOT NULL DEFAULT 0,
    CHECK ((phase='rework') = (reason IS NOT NULL))
)
"""


def _read(db, task):
    totals = dict.fromkeys(PHASES)
    counts = dict.fromkeys(PHASES, 0)
    reasons = {}
    active = None
    discarded = 0
    for phase, reason, start, end, ignored in db.execute(
        "SELECT phase,reason,started_ms,ended_ms,discarded FROM intervals WHERE task=? ORDER BY id",
        (task,),
    ):
        if ignored:
            discarded += 1
        elif end is None:
            active = {"phase": phase, "reason": reason, "started_ms": start}
        else:
            totals[phase] = (totals[phase] or 0) + end - start
            counts[phase] += 1
            if reason:
                reasons[reason] = reasons.get(reason, 0) + end - start
    return {
        "task": task,
        "active": active,
        "elapsed_ms": totals,
        "intervals": counts,
        "rework_ms": reasons,
        "discarded": discarded,
    }


def track(folder, task, action, phase=None, reason=None):
    """One foreground timeline per planning directory, including across restarts."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", task):
        raise ValueError("use a local issue or plan ID")
    if action not in ("start", "switch", "stop", "discard", "report"):
        raise ValueError("unknown action")
    if (phase in PHASES) != (action in ("start", "switch")) or (
        phase is not None and phase not in PHASES
    ):
        raise ValueError("supply a phase for start or switch only")
    if reason not in REASONS if phase == "rework" else reason is not None:
        raise ValueError("provide a reason only for rework")
    folder = Path(folder)
    path = folder / "madk-timing.sqlite3"
    if not folder.is_dir() or folder.is_symlink() or path.is_symlink():
        raise ValueError("use a trusted existing planning directory")
    if action == "report" and not path.is_file():
        raise ValueError("no timing database")
    with closing(sqlite3.connect(path, timeout=3)) as db, db:
        if action == "report":
            db.execute("PRAGMA query_only=ON")
            return _read(db, task)
        db.execute("BEGIN IMMEDIATE")
        db.execute(DDL)
        last = db.execute(
            "SELECT id,task,phase,reason,started_ms,ended_ms FROM intervals "
            "ORDER BY id DESC LIMIT 1"
        ).fetchone()
        now = time.time_ns() // 1_000_000
        running = last and last[5] is None
        if running and last[1] != task:
            raise ValueError("another task is active")
        if action == "start" and running:
            if last[2:4] == (phase, reason):
                return _read(db, task)
            raise ValueError("stop or switch the current interval")
        if action != "start" and not running:
            raise ValueError("no active interval")
        if last and now < (last[4] if running else last[5]):
            raise ValueError("clock moved backwards")
        if action == "switch" and last[2:4] == (phase, reason):
            return _read(db, task)
        if running:
            db.execute(
                "UPDATE intervals SET ended_ms=?,discarded=? WHERE id=?",
                (now, action == "discard", last[0]),
            )
        if action in ("start", "switch"):
            db.execute(
                "INSERT INTO intervals(task,phase,reason,started_ms) VALUES(?,?,?,?)",
                (task, phase, reason, now),
            )
        return _read(db, task)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("--planning", type=Path, default=Path(".planning"))
    p.add_argument("task")
    p.add_argument("action", choices=("start", "switch", "stop", "discard", "report"))
    p.add_argument("phase", nargs="?", choices=PHASES)
    p.add_argument("--reason", choices=REASONS)
    args = p.parse_args(argv)
    try:
        report = track(args.planning, args.task, args.action, args.phase, args.reason)
    except (ValueError, sqlite3.Error, OSError) as exc:
        print(
            str(exc) if isinstance(exc, ValueError) else "timing store unavailable", file=sys.stderr
        )
        return 2
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
