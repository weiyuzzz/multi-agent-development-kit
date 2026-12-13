"""Persist scoped, version-specific Leader references alongside the inbox cursor."""

import re
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path

from .team import PROJECT

REFERENCE = re.compile(r"^(?:恢复原任务，)?替代原预留评论 ([1-9][0-9]{0,18})(?: 和旧基线)?。")
REFERENCE_HINT = re.compile(r"替代\s*(?:原\s*)?预留")


def reference(body):
    lines = body.splitlines()
    declaration = lines[2] if len(lines) > 2 else ""
    match = REFERENCE.match(declaration)
    hints = REFERENCE_HINT.findall(body)
    if match and len(hints) == 1:
        return match[1]
    return "?" if hints else ""


def record(db, rows, references):
    db.execute(
        "CREATE TABLE IF NOT EXISTS history(id INTEGER, updated TEXT, task TEXT, stage TEXT, target TEXT, PRIMARY KEY(id,updated))"
    )
    db.execute(
        "INSERT OR IGNORE INTO history SELECT id,updated,task,stage,'' FROM seen WHERE task IS NOT NULL"
    )
    for identifier, _, updated, _, task, stage in rows:
        if task:
            db.execute(
                "INSERT OR REPLACE INTO history VALUES (?,?,?,?,?)",
                (identifier, updated, task, stage, references[identifier]),
            )


def decisions(directory, account, issue):
    path = Path(directory) / PROJECT / account / str(issue) / "inbox.sqlite3"
    if not path.exists() or path.is_symlink():
        return {}
    with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='history'").fetchone():
            return {}
        groups = defaultdict(dict)
        for identifier, updated, task, stage, target, visible in db.execute(
            "SELECT h.*, s.visible FROM history h LEFT JOIN seen s ON h.id=s.id "
            "AND h.updated=s.updated AND h.task=s.task"
        ):
            groups[task][identifier, updated] = (stage, target, visible)
    result = {}
    for task, versions in groups.items():
        active = {key: row for key, row in versions.items() if row[2]}
        ids = {key[0] for key in versions}
        if len(ids) == 1 and active and not any(row[1] for row in versions.values()):
            continue
        result[task] = None
        if len(ids) != 2 or len(active) != 2:
            continue
        for key, (stage, target, _) in active.items():
            old = next(other for other in active if other != key)
            if (
                stage == "candidate"
                and target == str(old[0])
                and active[old][:2] == ("reserved", "")
                and old[1] <= key[1]
            ):
                result[task] = (old, key)
    return result
