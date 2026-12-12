"""Durable synthetic source, delivery acknowledgements and local control state."""

import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path


def now():
    return datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


class AlreadyRunning(Exception):
    pass


@contextmanager
def exclusive(root):
    # A separate rollback-mode DB keeps the long-lived lock off the queue.
    with closing(sqlite3.connect(root / "owner.db", timeout=0.5)) as lock:
        try:
            if lock.execute("PRAGMA journal_mode").fetchone()[0] != "delete":
                raise ValueError("Expected local rollback-mode lock")
            lock.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as error:
            if error.sqlite_errorcode == sqlite3.SQLITE_BUSY:
                raise AlreadyRunning from None
            raise
        yield


def _locked(root):
    with closing(sqlite3.connect(root / "owner.db", timeout=0)) as probe:
        try:
            probe.execute("SELECT count(*) FROM sqlite_master").fetchone()
        except sqlite3.OperationalError as error:
            if error.sqlite_errorcode == sqlite3.SQLITE_BUSY:
                return True
            raise
    return False


@contextmanager
def connect(root):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(root / "source.db")) as db:
        db.row_factory = sqlite3.Row
        with db:
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0 and not db.execute("SELECT 1 FROM sqlite_master").fetchone():
                if any(root.glob("usage-*.sqlite3")):
                    raise ValueError("Restore missing source before opening a cache")
                db.execute("""CREATE TABLE control(
                    id INTEGER PRIMARY KEY CHECK(id=1), offline INTEGER DEFAULT 0,
                    stopping INTEGER DEFAULT 0, phase TEXT DEFAULT 'stopped',
                    heartbeat TEXT, generation INTEGER DEFAULT 0)""")
                db.execute("INSERT INTO control(id) VALUES(1)")
                db.execute("""CREATE TABLE source(
                    seq INTEGER PRIMARY KEY, batch TEXT UNIQUE NOT NULL,
                    observed TEXT NOT NULL, synced TEXT)""")
                db.execute("PRAGMA application_id = 0x4D534831")
                db.execute("PRAGMA user_version = 1")
            elif version != 1 or db.execute("PRAGMA application_id").fetchone()[0] != 0x4D534831:
                raise ValueError("Unsupported source")
        yield db


def enqueue(root, project, events, *, head, observed_at, snapshot=None):
    """Append trusted synthetic batches only. Exact retransmissions share one receipt."""
    batch = json.dumps(
        {
            "schema_version": "1.0",
            "project": project,
            "events": list(events),
            "head": head,
            "snapshot": snapshot,
        },
        sort_keys=True,
        allow_nan=False,
    )
    observed = datetime.fromisoformat(observed_at)
    if observed.utcoffset() is None:
        raise ValueError("Missing time zone")
    timestamp = observed.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")
    with connect(root) as db, db:
        db.execute(
            "INSERT INTO source(batch,observed) VALUES(?,?) "
            "ON CONFLICT(batch) DO UPDATE SET observed=max(observed,excluded.observed)",
            (batch, timestamp),
        )


def control(root, command):
    sql = {
        "stop": "UPDATE control SET stopping=1 WHERE phase='running'",
        "offline": "UPDATE control SET offline=1",
        "online": "UPDATE control SET offline=0",
    }
    with connect(root) as db, db:
        db.execute(sql[command])


def health(root):
    with connect(root) as db, db:
        db.execute("BEGIN")
        state = db.execute("SELECT * FROM control").fetchone()
        pending, observed, synced = db.execute(
            "SELECT count(*) FILTER(WHERE synced IS NULL), max(observed), max(synced) FROM source"
        ).fetchone()
        phase = state["phase"]
        if phase in ("running", "rebuilding"):
            if not _locked(root):
                phase = "interrupted"
            elif state["stopping"]:
                phase = "stopping"
            elif (
                datetime.now(UTC) - datetime.fromisoformat(state["heartbeat"])
            ).total_seconds() > 10:
                phase = "stale"
        return {
            "schema_version": "1.0",
            "phase": phase,
            "offline": bool(state["offline"]),
            "heartbeat_at": state["heartbeat"],
            "pending": pending,
            "last_observed_at": observed,
            "last_successful_sync_at": synced,
            "generation": state["generation"],
        }
