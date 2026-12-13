"""Single-assignment intake for a dedicated synthetic Worker Host."""

import copy
import json
import os
import sqlite3
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock

from ..heartbeat import DEFAULT_STALE_AFTER_SECONDS, fresh_at_source
from ..intake_preflight import IntakePreflight, LocalBinding
from ..worker_host.adapters import LocalSource, MockExecutor, RecoverableError
from ..worker_host.service import WorkerHost
from ..worker_host.store import HostControl, identity_key


@dataclass(frozen=True)
class Result:
    outcome: str
    run_id: str
    reason: str | None = None
    # Local callers can compare the actual checkout. Never expose it in public JSON.
    workspace: Path | None = field(default=None, repr=False)

    def to_dict(self):
        return {
            "schema_version": "1.0",
            "outcome": self.outcome,
            "run_id": self.run_id,
            "reason": self.reason,
        }


class _Blocked(Exception):
    pass


def _record(path, digest):
    # An incomplete write must never be interpreted as permission to retry.
    with path.open("x", encoding="ascii") as stream:
        stream.write(digest)
        stream.flush()
        os.fsync(stream.fileno())


def _matches(path, digest):
    if path.is_symlink() or not path.is_file():
        return False
    with path.open("rb") as stream:
        return stream.read(65) == digest.encode("ascii")


class _OnlyTarget(LocalSource):
    def __init__(self, db, bridge):
        super().__init__(db)
        self.bridge = bridge

    def check_available(self):
        # Called inside WorkerHost's write transaction, before any reconciliation.
        status = self.bridge.control.status(self.bridge.clock())
        if status["current"] or status["reserved"]:
            raise _Blocked("host_occupied")
        try:
            super().check_available()
        except RecoverableError:
            raise _Blocked("source_unavailable") from None

    def assigned_to(self, project, worker):
        if not self.bridge.dispatch:
            return []
        offer = self.observe(project, self.bridge.task)
        if not offer or not offer.permits(project, worker):
            raise _Blocked("authorization_mismatch")
        if offer.grant != "active":
            raise _Blocked("reserved_offer")
        if offer.branch != self.bridge.branch or offer.task_id != self.bridge.task:
            raise _Blocked("offer_mismatch")
        return [offer]


class _BoundCounter:
    """Translate the Host logical slot to the verified checkout, never a fallback."""

    def __init__(self, db, bridge):
        self.counter = MockExecutor(db)
        self.bridge = bridge

    def inspect(self, run_id):
        if self.counter.inspect(run_id) is not None:
            raise _Blocked("reconciliation_required")

    def start(self, run_id, workspace, steps):
        b = self.bridge
        if not b.dispatch or run_id != b.run_id or workspace != b.slot:
            raise _Blocked("slot_mismatch")
        if os.path.lexists(workspace) or workspace.resolve() != workspace:
            raise _Blocked("slot_occupied")
        # The Host holds the mock authorization write lock throughout this call.
        decision = b.preflight.reconcile(b.packet, b.binding)
        if decision.outcome != "reconciled":
            raise _Blocked(decision.reason)
        if decision.run_id != run_id or decision.workspace != str(b.checkout):
            raise _Blocked("checkout_mismatch")
        digest = b.verify_binding()
        _record(b.intent, digest)
        return self.counter.start(run_id, b.checkout, steps)

    def advance(self, run_id):
        raise _Blocked("host_occupied")

    def cancel(self, run_id):
        raise _Blocked("host_occupied")


class IntakeBridge:
    """One pinned delivery. Call prepare and claim inside the owned session."""

    def __init__(
        self,
        root,
        control: HostControl,
        packet: dict,
        binding: LocalBinding,
        *,
        clock=time.time,
        stale_after=DEFAULT_STALE_AFTER_SECONDS,
    ):
        self.control = control
        self.clock = clock
        self.packet = copy.deepcopy(packet)
        self.binding = binding
        self.task = self.packet["assignment_id"]
        self.branch = self.packet["branch"]
        self.run_id = identity_key(control.key[0], self.task)
        self.preflight = IntakePreflight(root, control, clock=clock)
        self.checkout = self.preflight.root / "workspaces" / self.run_id / "checkout"
        self.slot = control.store.root / "workspaces" / self.run_id
        self.ready = control.store.root / (self.run_id + ".ready")
        self.intent = self.preflight.root / (self.run_id + ".intent")
        self.dispatch = False
        self.active = False
        self.lock = Lock()
        self.host = WorkerHost(
            control,
            clock=clock,
            stale_after=stale_after,
            source=lambda db: _OnlyTarget(db, self),
            executor=lambda db: _BoundCounter(db, self),
        )

    def digest(self):
        stat = self.checkout.stat()
        return identity_key(
            "bridge-v1",
            *self.control.key,
            str(self.control.store.root),
            json.dumps(self.packet, sort_keys=True),
            self.binding.repository,
            str(Path(self.binding.source).resolve()),
            self.binding.expected_commit,
            str(self.checkout),
            str(stat.st_dev),
            str(stat.st_ino),
        )

    def verify_binding(self):
        digest = self.digest()
        if (
            self.checkout.resolve() != self.checkout
            or not self.checkout.is_dir()
            or not _matches(self.ready, digest)
        ):
            raise _Blocked("binding_mismatch")
        status = self.control.status(self.clock())
        if status["online_status"] != "online" or not fresh_at_source(
            status["heartbeat_at"], status["observed_at"], status["stale_after_seconds"]
        ):
            raise _Blocked("host_unavailable")
        return digest

    @contextmanager
    def session(self):
        with self.host.session():
            try:
                # Prime the heartbeat without accepting any assignment, including siblings.
                try:
                    self.host.poll()
                except _Blocked:
                    pass
                self.active = True
                yield self
            finally:
                with self.lock:
                    self.active = False

    def prepare(self):
        return self._deliver(False)

    def claim(self):
        return self._deliver(True)

    def _deliver(self, claim):
        with self.lock:
            try:
                if not self.active:
                    raise _Blocked("session_required")
                if os.path.lexists(self.intent):
                    return self._existing()
                if not claim:
                    decision = self.preflight.prepare(self.packet, self.binding)
                    if decision.outcome == "blocked":
                        raise _Blocked(decision.reason)
                    if decision.run_id != self.run_id:
                        raise _Blocked("binding_mismatch")
                    if decision.outcome == "prepared":
                        if decision.workspace != str(self.checkout):
                            raise _Blocked("checkout_mismatch")
                        _record(self.ready, self.digest())
                    self.verify_binding()
                    return Result(decision.outcome, self.run_id, workspace=self.checkout)
                if not self.ready.is_file():
                    raise _Blocked("preparation_missing")
                self.verify_binding()
                self.dispatch = True
                try:
                    if not self.host.poll():
                        raise _Blocked("stop_requested")
                finally:
                    self.dispatch = False
                if not os.path.lexists(self.intent):
                    raise _Blocked("not_dispatched")
                return self._existing(started=True)
            except _Blocked as exc:
                return Result("blocked", self.run_id, str(exc))
            except (OSError, sqlite3.Error, RuntimeError, ValueError, TypeError, KeyError):
                return Result("blocked", self.run_id, "reconciliation_required")

    def _existing(self, *, started=False):
        digest = self.verify_binding()
        if not _matches(self.intent, digest):
            raise _Blocked("binding_mismatch")
        current = self.control.status(self.clock())["current"]
        with closing(self.control.store.connect()) as db:
            receipt = MockExecutor(db).inspect(self.run_id)
        if (
            not current
            or current["task_id"] != self.task
            or current["branch"] != self.branch
            or current["run_id"] != self.run_id
            or current["workspace"] != str(self.slot)
            or receipt is None
            or receipt.state != "running"
        ):
            raise _Blocked("reconciliation_required")
        return Result("started" if started else "duplicate", self.run_id, workspace=self.checkout)
