"""Versioned storage for simulated authority, local execution receipts and host state."""

import hashlib
import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import astuple
from pathlib import Path

from ..heartbeat import DEFAULT_STALE_AFTER_SECONDS, fresh_at_source
from .adapters import Offer

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS workers (
    project TEXT NOT NULL,
    worker TEXT NOT NULL,
    capabilities TEXT NOT NULL DEFAULT '[]',
    heartbeat REAL,
    stale_after REAL NOT NULL DEFAULT {DEFAULT_STALE_AFTER_SECONDS},
    running INTEGER NOT NULL DEFAULT 0,
    accepting INTEGER NOT NULL DEFAULT 1,
    stop_requested INTEGER NOT NULL DEFAULT 0,
    execution_state TEXT NOT NULL DEFAULT 'idle',
    error_count INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    block_reason TEXT,
    PRIMARY KEY (project, worker)
);
CREATE TABLE IF NOT EXISTS mock_source (online INTEGER NOT NULL);
INSERT INTO mock_source (online) SELECT 1 WHERE NOT EXISTS (SELECT 1 FROM mock_source);
CREATE TABLE IF NOT EXISTS mock_offers (
    project TEXT NOT NULL, task_id TEXT NOT NULL, worker TEXT NOT NULL,
    branch TEXT NOT NULL, owner TEXT NOT NULL, observed_branch TEXT NOT NULL,
    authorized INTEGER NOT NULL, grant TEXT NOT NULL, steps INTEGER NOT NULL,
    revoked INTEGER NOT NULL, conflict INTEGER NOT NULL,
    activated INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (project, task_id)
);
CREATE TABLE IF NOT EXISTS tasks (
    project TEXT NOT NULL, task_id TEXT NOT NULL, worker TEXT NOT NULL,
    branch TEXT NOT NULL, run_id TEXT NOT NULL UNIQUE, state TEXT NOT NULL,
    started_at REAL, PRIMARY KEY (project, task_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active ON tasks (project, worker) WHERE state = 'running';
CREATE UNIQUE INDEX IF NOT EXISTS one_reserved ON tasks (project, worker) WHERE state = 'reserved';
CREATE TABLE IF NOT EXISTS mock_receipts (
    run_id TEXT PRIMARY KEY, steps INTEGER NOT NULL, steps_done INTEGER NOT NULL,
    state TEXT NOT NULL
);
PRAGMA user_version = 1;
"""


def identity_key(*parts: str) -> str:
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


class HostAlreadyRunning(Exception):
    pass


class StateStore:
    def __init__(self, root: Path, *, read_only: bool = False):
        self.root = root.resolve()
        self.read_only = read_only
        if not read_only:
            self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "worker-host.sqlite3"
        with closing(self.connect()) as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0 and not read_only:
                db.executescript("BEGIN IMMEDIATE;\n" + SCHEMA + "COMMIT;")
            elif version != 1:
                raise ValueError(f"unsupported Worker Host storage version: {version}")

    def connect(self) -> sqlite3.Connection:
        if self.read_only:
            db = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)
        else:
            db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        return db

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    @contextmanager
    def host_lock(self, project: str, worker: str) -> Iterator[None]:
        locks = self.root / "locks"
        locks.mkdir(exist_ok=True)
        lock_path = locks / f"{identity_key(project, worker)}.sqlite3"
        with closing(sqlite3.connect(lock_path, timeout=0)) as lock:
            try:
                lock.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as exc:
                if exc.sqlite_errorcode == sqlite3.SQLITE_BUSY:
                    raise HostAlreadyRunning("Worker already running for this project") from exc
                raise
            yield

    def offer(self, offer: Offer) -> str:
        """Publish idempotently. Conflicting deliveries quarantine the assignment ID."""
        with self.write() as db:
            existing = db.execute(
                "SELECT * FROM mock_offers WHERE project = ? AND task_id = ?",
                (offer.project, offer.task_id),
            ).fetchone()
            if existing is None:
                db.execute(
                    "INSERT INTO mock_offers VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)",
                    astuple(offer),
                )
                return "offered"
            if existing["revoked"]:
                return "revoked"
            if existing["conflict"]:
                return "conflict"
            # The grant can change only through an explicit activation.
            if tuple(existing)[:-1] == astuple(offer):
                return "duplicate"
            db.execute(
                "UPDATE mock_offers SET conflict = 1 WHERE project = ? AND task_id = ?",
                (offer.project, offer.task_id),
            )
            return "conflict"

    def activate(self, project: str, worker: str, task_id: str) -> None:
        with self.write() as db:
            row = db.execute(
                """
                UPDATE mock_offers SET activated = 1
                WHERE project = ? AND worker = ? AND task_id = ? AND authorized = 1 AND revoked = 0
                  AND conflict = 0 AND worker = owner AND branch = observed_branch
                """,
                (project, worker, task_id),
            )
            if not row.rowcount:
                raise ValueError("no valid simulated offer to activate")

    def revoke(self, project: str, worker: str, task_id: str) -> None:
        with self.write() as db:
            row = db.execute(
                "UPDATE mock_offers SET revoked = 1 WHERE project = ? AND worker = ? AND task_id = ?",
                (project, worker, task_id),
            )
            if not row.rowcount:
                raise ValueError("simulated offer does not exist")

    def set_online(self, online: bool) -> None:
        with self.write() as db:
            db.execute("UPDATE mock_source SET online = ?", (online,))


class HostControl:
    """Local control and status operations shared by the CLI and future API adapters."""

    def __init__(self, store: StateStore, project: str, worker: str):
        self.store = store
        self.key = project, worker

    def request(self, action: str) -> None:
        changes = {
            "pause": "accepting = 0",
            "resume": "accepting = 1",
            "stop": "stop_requested = 1",
        }
        with self.store.write() as db:
            db.execute("INSERT OR IGNORE INTO workers (project, worker) VALUES (?, ?)", self.key)
            db.execute(
                f"UPDATE workers SET {changes[action]} WHERE project = ? AND worker = ?", self.key
            )

    def status(self, now: float | None = None) -> dict:
        with closing(self.store.connect()) as db:
            db.execute("BEGIN")
            host = db.execute(
                "SELECT * FROM workers WHERE project = ? AND worker = ?", self.key
            ).fetchone()
            tasks = db.execute(
                """
                SELECT tasks.task_id, tasks.branch, tasks.run_id, tasks.state, tasks.started_at,
                    coalesce(mock_receipts.steps_done, 0) AS steps_done
                FROM tasks LEFT JOIN mock_receipts USING (run_id)
                WHERE tasks.project = ? AND tasks.worker = ?
                ORDER BY tasks.rowid
                """,
                self.key,
            ).fetchall()
        observed_at = time.time() if now is None else now
        heartbeat = host["heartbeat"] if host else None
        stale_after = host["stale_after"] if host else DEFAULT_STALE_AFTER_SECONDS
        online = "stopped"
        execution = host["execution_state"] if host else "idle"
        if host and host["running"]:
            online = "online" if fresh_at_source(heartbeat, observed_at, stale_after) else "unknown"
            if online == "unknown":
                execution = "unknown"

        def summary(row: sqlite3.Row) -> dict:
            workspace = self.store.root / "workspaces" / row["run_id"]
            return {
                **dict(row),
                "workspace": str(workspace) if row["started_at"] is not None else None,
            }

        return {
            "schema_version": 2,
            "project": self.key[0],
            "worker": self.key[1],
            "capabilities": json.loads(host["capabilities"]) if host else [],
            "heartbeat_at": heartbeat,
            "observed_at": observed_at,
            "stale_after_seconds": stale_after,
            "online_status": online,
            "accepting": bool(host["accepting"]) if host else True,
            "stop_requested": bool(host["stop_requested"]) if host else False,
            "execution_state": execution,
            "current": next((summary(row) for row in tasks if row["state"] == "running"), None),
            "reserved": next((summary(row) for row in tasks if row["state"] == "reserved"), None),
            "history": [summary(row) for row in tasks if row["state"] in ("completed", "revoked")],
            "consecutive_errors": host["error_count"] if host else 0,
            "last_error": host["last_error"] if host else None,
            "block_reason": host["block_reason"] if host else None,
        }
