"""Atomic, non-authoritative repository progress snapshots."""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .github import REPO, Failed, fetch

MAX_AGE = timedelta(minutes=5)
_APPLICATION = 0x4D505231


def _utc():
    return datetime.now(UTC)


def _stamp(instant):
    return instant.isoformat().replace("+00:00", "Z")


def _initialize(db):
    with db:
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        app = db.execute("PRAGMA application_id").fetchone()[0]
        if (app, version) == (_APPLICATION, 1):
            return
        if version or app or db.execute("SELECT 1 FROM sqlite_master").fetchone():
            raise Failed("cache_error")
        db.execute("""CREATE TABLE snapshot(
            id INTEGER PRIMARY KEY CHECK(id=1), attempted TEXT, observed TEXT, error TEXT)""")
        db.execute("INSERT INTO snapshot(id) VALUES(1)")
        db.execute("""CREATE TABLE items(
            number INTEGER PRIMARY KEY, title TEXT NOT NULL, updated_at TEXT NOT NULL,
            head_sha TEXT)""")
        db.execute(f"PRAGMA application_id={_APPLICATION}")
        db.execute("PRAGMA user_version=1")


def _replace(db, issues, pulls, observed):
    with db:
        db.execute("DELETE FROM items")
        db.executemany(
            "INSERT INTO items VALUES(?,?,?,?)",
            (
                (row["number"], row["title"], row["updated_at"], row.get("head_sha"))
                for row in issues + pulls
            ),
        )
        db.execute("UPDATE snapshot SET observed=?, error=NULL", (observed,))


def _refresh(root, db):
    # Serialize the whole pass, including HTTP. Readers can still see the old snapshot.
    with closing(sqlite3.connect(root / "writer.db", timeout=0)) as lock:
        try:
            lock.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode == sqlite3.SQLITE_BUSY:
                return _read(db, "busy")
            raise
        with db:
            db.execute("UPDATE snapshot SET attempted=?, error='unconfirmed'", (_stamp(_utc()),))
        try:
            issues, pulls = fetch()
            _replace(db, issues, pulls, _stamp(_utc()))
        except Failed as exc:
            with db:
                db.execute("UPDATE snapshot SET error=?", (str(exc),))
        return _read(db, None)


def _response(observed=None, attempted=None, error=None, issues=None, pulls=None):
    fresh = False
    if observed and not error:
        age = _utc() - datetime.fromisoformat(observed)
        fresh = timedelta() <= age < MAX_AGE
    return {
        "schema_version": "1.0",
        "repository": REPO,
        "status": "unknown" if not observed else ("fresh" if fresh else "stale"),
        "observed_at": observed,
        "last_attempt_at": attempted,
        "error_code": error,
        "complete": bool(observed and not error),
        "stale": not fresh,
        "issue_count": len(issues) if issues is not None else None,
        "pr_count": len(pulls) if pulls is not None else None,
        "issues": issues,
        "pull_requests": pulls,
    }


def _read(db, error):
    with db:
        db.execute("BEGIN")
        attempted, observed, saved = db.execute(
            "SELECT attempted,observed,error FROM snapshot WHERE id=1"
        ).fetchone()
        if not observed:
            return _response(attempted=attempted, error=error or saved)
        issues, pulls = [], []
        for number, title, updated, sha in db.execute(
            "SELECT number,title,updated_at,head_sha FROM items ORDER BY number"
        ):
            item = {"number": number, "title": title, "state": "open", "updated_at": updated}
            if sha is None:
                issues.append(item)
            else:
                pulls.append({**item, "head_sha": sha})
        return _response(observed, attempted, error or saved, issues, pulls)


def progress(cache_dir: Path, *, live=False):
    """Cache only by default. An explicit live request performs a single pass."""
    try:
        root = Path(cache_dir)
        path = root / "progress.db"
        if not live and not path.exists():
            return _response()
        if root.is_symlink() or path.is_symlink() or (root / "writer.db").is_symlink():
            return _response(error="cache_error")
        root.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db:
            _initialize(db)
            return _refresh(root, db) if live else _read(db, None)
    except (OSError, sqlite3.Error, Failed, ValueError, TypeError):
        return _response(error="cache_error")
