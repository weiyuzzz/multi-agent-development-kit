"""Check a scoped inbox version against the reconciliation snapshot."""

import sqlite3
from contextlib import closing
from pathlib import Path

from madk_core.assignment_inbox.reconcile import decisions
from madk_core.assignment_inbox.team import PROJECT


def classify(directory, account, issue, item):
    path = Path(directory) / PROJECT / account / str(issue) / "inbox.sqlite3"
    if path.is_symlink() or not path.is_file():
        return "missing"
    task = item["task_id"]
    key = (item["comment_id"], item["updated_at"])
    try:
        with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)) as db:
            # Detect commits between the independent history and cursor reads.
            before = db.execute("PRAGMA data_version").fetchone()
            relations = decisions(directory, account, issue)
            rows = db.execute(
                "SELECT s.id,s.updated,s.stage,h.stage,h.target FROM seen s "
                "LEFT JOIN history h ON (s.id,s.updated,s.task)=(h.id,h.updated,h.task) "
                "WHERE s.task=? AND s.visible=1",
                (task,),
            ).fetchall()
            if before != db.execute("PRAGMA data_version").fetchone():
                return "changed"
    except (sqlite3.Error, OSError, ValueError):
        return "missing"
    if any(stage != recorded or target is None for _, _, stage, recorded, target in rows):
        return "missing"
    visible = {(identifier, updated): stage for identifier, updated, stage, _, _ in rows}
    if visible.get(key) != item["stage"]:
        return "changed"
    if task not in relations:
        return "single" if len(rows) == 1 and not rows[0][4] else "conflict"
    pair = relations[task]
    if not pair or set(pair) != visible.keys():
        return "conflict"
    return "superseded" if key == pair[0] else "replacement"
