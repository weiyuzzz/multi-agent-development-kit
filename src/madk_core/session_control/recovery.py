"""Local crash-recovery experiment for synthetic sessions only."""

import json
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import asdict
from pathlib import Path

from . import Command, Control, Receipt, Target


class LocalSession:
    """One SQLite file per synthetic assignment. Opening never creates a session."""

    @classmethod
    def create(cls, path: Path, target: Target):
        path.touch(exist_ok=False)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("PRAGMA user_version = 1")
            db.execute("CREATE TABLE session (target TEXT, state TEXT, pending TEXT)")
            db.execute(
                "INSERT INTO session VALUES (?, 'running', NULL)", (json.dumps(asdict(target)),)
            )
            db.execute("CREATE TABLE receipts (id TEXT PRIMARY KEY, snapshot TEXT NOT NULL)")
            db.execute("""CREATE TABLE evidence (
                id TEXT PRIMARY KEY REFERENCES receipts(id),
                result TEXT NOT NULL CHECK(result IN ('confirmed','failed','rejected'))
            )""")
        return cls(path, target)

    def __init__(self, path: Path, target: Target):
        self._uri = path.resolve().as_uri() + "?mode=rw"
        self._target = target
        with self._transaction():
            pass

    @contextmanager
    def _transaction(self):
        with closing(sqlite3.connect(self._uri, uri=True)) as db, db:
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("BEGIN IMMEDIATE")
            if db.execute("PRAGMA user_version").fetchone() != (1,):
                raise ValueError("unsupported recovery format")
            [(binding, state, pending)] = db.execute("SELECT target, state, pending FROM session")
            if json.loads(binding) != asdict(self._target):
                raise ValueError("target mismatch")
            if state not in ("running", "paused", "pause_requested", "unknown"):
                raise ValueError("invalid session state")
            if state in ("unknown", "pause_requested") and not pending:
                raise ValueError("missing pending command")
            yield db, state, pending

    @contextmanager
    def _operation(self, cmd: Command):
        # Load under the write lock. Another process may have advanced the session.
        with self._transaction() as (db, state, pending):
            control = Control(self._target)
            control.state = state
            control._pending = pending
            key = (cmd.command_id,)
            row = db.execute("SELECT snapshot FROM receipts WHERE id=?", key).fetchone()
            if not row and pending == cmd.command_id:
                raise ValueError("missing pending receipt")
            if row:
                data = json.loads(row[0])
                if data["schema_version"] != 1 or data["lease"] != "held":
                    raise ValueError("unsupported receipt")
                if data["command"] != asdict(cmd):
                    raise ValueError("command_id conflict")
                active = data["worker"] in ("sent", "unknown", "awaiting_approval")
                if active != (cmd.command_id == pending) or (
                    active and (data["worker"] == "unknown") != (state == "unknown")
                ):
                    raise ValueError("inconsistent pending receipt")
                control._records[cmd.command_id] = Receipt(
                    cmd,
                    data["issued_at"],
                    data["worker"],
                    data["leader"],
                    data["attempts"],
                    data["decision"],
                )
            yield control, db
            snapshot = control.snapshot(cmd)
            if row and data == snapshot:
                return
            db.execute("UPDATE session SET state=?, pending=?", (control.state, control._pending))
            db.execute(
                """INSERT INTO receipts VALUES (?, ?)
                          ON CONFLICT(id) DO UPDATE SET snapshot=excluded.snapshot""",
                (cmd.command_id, json.dumps(snapshot)),
            )

    def issue(self, cmd: Command, *, leader_online: bool = True) -> Receipt:
        with self._operation(cmd) as (control, _):
            control.sim.leader_online = leader_online
            return control.issue(cmd)

    def decide(self, cmd: Command, decision: str) -> Receipt:
        with self._operation(cmd) as (control, _):
            return control.decide(cmd, decision)

    def retry_sync(self, cmd: Command, *, leader_online: bool = True) -> Receipt:
        with self._operation(cmd) as (control, _):
            control.sim.leader_online = leader_online
            return control.retry_sync(cmd)

    def timeout(self, cmd: Command) -> Receipt:
        with self._operation(cmd) as (control, _):
            return control.timeout(cmd)

    def snapshot(self, cmd: Command) -> dict:
        with self._operation(cmd) as (control, _):
            return control.snapshot(cmd)

    def deliver(
        self, cmd: Command, *, result: str = "confirmed", lose_receipt: bool = False
    ) -> Receipt:
        if result not in ("confirmed", "failed", "rejected"):
            raise ValueError("invalid result")
        return self.deliver_with(cmd, lambda: result, lose_receipt=lose_receipt)

    def deliver_with(self, cmd: Command, apply, *, lose_receipt: bool = False) -> Receipt:
        """Run a trusted local operation at most once. Failure leaves the fence unknown."""
        # Commit a fence before any side effect. Only this caller saw 'sent'.
        with self._operation(cmd) as (control, _):
            record = control._current(cmd)
            if record.worker != "sent":
                return record
            unknown = control.timeout(cmd)

        result = apply()
        if result not in ("confirmed", "failed", "rejected"):
            raise ValueError("invalid result")
        # Independent synthetic Worker evidence survives loss of the controller reply.
        with self._transaction() as (db, _, pending):
            if pending != cmd.command_id:
                raise ValueError("unexpected pending command")
            control.sim.execute(cmd, result)
            db.execute(
                "INSERT INTO evidence VALUES (?, ?)",
                (cmd.command_id, control.sim.results[cmd.command_id]),
            )
        if lose_receipt:
            return unknown
        return self.reconcile(cmd)

    def reconcile(self, cmd: Command) -> Receipt:
        with self._operation(cmd) as (control, db):
            row = db.execute("SELECT result FROM evidence WHERE id=?", (cmd.command_id,)).fetchone()
            if row:
                control.sim.results[cmd.command_id] = row[0]
            return control.reconcile(cmd)
