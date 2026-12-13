"""Cooperative polling host for one project and Worker identity."""

import json
import logging
import sqlite3
import time
from collections.abc import Callable
from contextlib import contextmanager

from ..heartbeat import valid_deadline
from .adapters import AssignmentSource, Executor, LocalSource, MockExecutor, Offer, RecoverableError
from .store import DEFAULT_STALE_AFTER_SECONDS, HostControl, identity_key

LOG = logging.getLogger(__name__)


class WorkerHost:
    def __init__(
        self,
        control: HostControl,
        *,
        single_task: tuple[str, str] | None = None,
        interval: float = 1,
        stale_after: float = DEFAULT_STALE_AFTER_SECONDS,
        capabilities: tuple[str, ...] = (),
        clock: Callable[[], float] = time.time,
        source: Callable[[sqlite3.Connection], AssignmentSource] = LocalSource,
        executor: Callable[[sqlite3.Connection], Executor] = MockExecutor,
    ):
        if not valid_deadline(stale_after):
            raise ValueError("stale_after must be a finite positive number")
        self.control = control
        self.store = control.store
        self.project, self.worker = control.key
        self.single_task = single_task
        self.interval = interval
        self.stale_after = stale_after
        self.capabilities = capabilities
        self.clock = clock
        self.source = source
        self.executor = executor

    @contextmanager
    def session(self):
        """Hold the process lock through shutdown, including the last checkpoint."""
        with self.store.host_lock(self.project, self.worker):
            with self.store.write() as db:
                db.execute(
                    """
                    INSERT INTO workers (project, worker, heartbeat, stale_after,
                        capabilities, running, execution_state)
                    VALUES (?, ?, ?, ?, ?, 1, 'checking')
                    ON CONFLICT(project, worker) DO UPDATE SET heartbeat = excluded.heartbeat,
                        stale_after = excluded.stale_after, capabilities = excluded.capabilities,
                        running = 1, stop_requested = 0, execution_state = 'checking'
                    """,
                    (
                        *self.control.key,
                        self.clock(),
                        self.stale_after,
                        json.dumps(self.capabilities),
                    ),
                )
            try:
                yield
            finally:
                with self.store.write() as db:
                    state = "checkpointed" if self._slot(db, "running") else "idle"
                    db.execute(
                        """
                        UPDATE workers SET running = 0, stop_requested = 0, execution_state = ?
                        WHERE project = ? AND worker = ?
                        """,
                        (state, *self.control.key),
                    )

    def run(self, stopping: Callable[[], bool]) -> None:
        with self.session():
            while not stopping() and self.poll():
                time.sleep(self.interval)

    def poll(self) -> bool:
        """Poll once inside a session. False means that graceful stop was requested."""
        try:
            with self.store.write() as db:
                host = db.execute(
                    "SELECT * FROM workers WHERE project = ? AND worker = ?", self.control.key
                ).fetchone()
                if host["stop_requested"]:
                    return False
                source, executor = self.source(db), self.executor(db)
                source.check_available()
                reason = self._reconcile_current(db, source, executor)
                self._reconcile_reserved(db, source)
                if host["accepting"] and reason is None:
                    if self.single_task is None:
                        self._accept(db, source, executor)
                    elif self._slot(db, "running") is None:
                        reason = self._claim_single(db, source, executor)
                state = "running" if self._slot(db, "running") else "idle"
                if reason:
                    state = "blocked"
                self._record(db, state, reason=reason)
        except RecoverableError as exc:
            with self.store.write() as db:
                previous = db.execute(
                    "SELECT error_count FROM workers WHERE project = ? AND worker = ?",
                    self.control.key,
                ).fetchone()[0]
                count = previous + 1
                self._record(db, "retrying", count=count, error=exc.code)
            if count == 3:
                LOG.warning("Worker Host poll failed three times: %s", exc.code)
        return True

    def _record(self, db, state, *, reason=None, count=0, error=None):
        db.execute(
            """
            UPDATE workers SET heartbeat = ?, execution_state = ?, block_reason = ?,
                error_count = ?, last_error = ?
            WHERE project = ? AND worker = ?
            """,
            (self.clock(), state, reason, count, error, *self.control.key),
        )

    def _slot(self, db, state):
        return db.execute(
            "SELECT * FROM tasks WHERE project = ? AND worker = ? AND state = ?",
            (*self.control.key, state),
        ).fetchone()

    def _reconcile_current(self, db, source: AssignmentSource, executor: Executor) -> str | None:
        current = self._slot(db, "running")
        if current is None:
            return None
        if self.single_task is not None and self.single_task != (
            current["task_id"], current["branch"]
        ):
            return "other_task_held"
        offer = source.observe(self.project, current["task_id"])
        if offer is None:
            return "assignment_missing"
        run_id = current["run_id"]
        receipt = executor.inspect(run_id)
        if receipt is None:
            return "execution_receipt_missing"
        if receipt.state in ("completed", "revoked"):
            self._set_state(db, run_id, receipt.state)
            return None
        same_assignment = (
            offer.task_id == current["task_id"]
            and offer.project == self.project
            and offer.worker == self.worker
            and offer.branch == current["branch"]
        )
        if same_assignment and offer.revoked:
            receipt = executor.cancel(run_id)
        elif (
            same_assignment and offer.grant == "active" and offer.permits(self.project, self.worker)
        ):
            workspace = self.store.root / "workspaces" / run_id
            if not workspace.is_dir():
                return "workspace_missing"
            if workspace.resolve() != workspace:
                return "workspace_redirected"
            receipt = executor.advance(run_id)
        else:
            return "assignment_conflict"
        self._set_state(db, run_id, receipt.state)
        return None

    def _set_state(self, db, run_id, state):
        db.execute("UPDATE tasks SET state = ? WHERE run_id = ?", (state, run_id))

    def _reconcile_reserved(self, db, source: AssignmentSource) -> None:
        reserved = self._slot(db, "reserved")
        if reserved is None or (
            self.single_task is not None
            and self.single_task != (reserved["task_id"], reserved["branch"])
        ):
            return
        offer = source.observe(self.project, reserved["task_id"])
        if (
            offer is not None
            and offer.revoked
            and offer.project == self.project
            and offer.worker == self.worker
            and offer.task_id == reserved["task_id"]
            and offer.branch == reserved["branch"]
        ):
            self._set_state(db, reserved["run_id"], "revoked")

    def _claim_single(self, db, source: AssignmentSource, executor: Executor) -> str | None:
        """Select one exact Active offer inside the same transaction as its receipt."""
        task_id, branch = self.single_task
        run_id = identity_key(self.project, task_id)
        previous = db.execute("SELECT * FROM tasks WHERE run_id = ?", (run_id,)).fetchone()
        if previous is not None:
            if previous["worker"] != self.worker or previous["branch"] != branch:
                return "assignment_conflict"
            if previous["state"] != "reserved":
                return None  # A terminal receipt must never start another run.
        offer = source.observe(self.project, task_id)
        if offer is None:
            return None  # Keep heartbeating until the selected assignment arrives.
        if (
            offer.task_id != task_id
            or offer.branch != branch
            or not offer.permits(self.project, self.worker)
        ):
            return "assignment_conflict"
        if offer.grant != "active":
            return "awaiting_active"
        self._start(db, executor, offer, run_id)
        return None

    def _accept(self, db, source: AssignmentSource, executor: Executor):
        reserved = self._slot(db, "reserved")
        has_current = self._slot(db, "running") is not None
        for offered in source.assigned_to(self.project, self.worker):
            offer = source.observe(self.project, offered.task_id)
            if offer is None or not offer.permits(self.project, self.worker):
                continue
            run_id = identity_key(self.project, offer.task_id)
            existing = db.execute("SELECT state FROM tasks WHERE run_id = ?", (run_id,)).fetchone()
            if existing is not None and existing["state"] != "reserved":
                continue
            if offer.grant == "active" and not has_current:
                self._start(db, executor, offer, run_id)
                has_current = self._slot(db, "running") is not None
                if existing is not None:
                    reserved = None
            elif offer.grant == "reserved" and reserved is None and existing is None:
                self._remember(db, offer, run_id, "reserved")
                reserved = self._slot(db, "reserved")
            if has_current and reserved is not None:
                break

    def _start(self, db, executor: Executor, offer: Offer, run_id: str):
        receipt = executor.inspect(run_id)
        if receipt is None:
            workspace = self.store.root / "workspaces" / run_id
            receipt = executor.start(run_id, workspace, offer.steps)
        self._remember(db, offer, run_id, receipt.state, started_at=self.clock())

    def _remember(self, db, offer, run_id, state, *, started_at=None):
        db.execute(
            """
            INSERT INTO tasks (project, task_id, worker, branch, run_id, state, started_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
                state = excluded.state, started_at = excluded.started_at
            """,
            (self.project, offer.task_id, self.worker, offer.branch, run_id, state, started_at),
        )
