"""Offline bridge for a single already-running synthetic Worker Host task."""

import json
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from threading import Lock
from time import time

from madk_core.session_control import Command, Target
from madk_core.session_control.recovery import LocalSession
from madk_core.worker_host.adapters import LocalSource, MockExecutor
from madk_core.worker_host.service import WorkerHost
from madk_core.worker_host.store import HostControl, identity_key


@dataclass(frozen=True)
class Binding:
    target: Target
    task_id: str
    run_id: str

    def __post_init__(self):
        if not self.task_id.strip() or self.run_id != identity_key(
            self.target.project_id, self.task_id
        ):
            raise ValueError("invalid task/run binding")


class _CurrentOnly(LocalSource):
    """The bridge must never pick up another task, even on completion."""

    def assigned_to(self, project, worker):
        return []


class HostSession:
    def __init__(self, control: HostControl, binding: Binding, *, clock=time):
        target = binding.target
        if control.key != (target.project_id, target.agent_id):
            raise ValueError("host identity mismatch")
        self.control = control
        self.binding = binding
        self.clock = clock
        self._root = control.store.root / "host-session" / binding.run_id
        self._lock = Lock()
        self._host = WorkerHost(control, source=_CurrentOnly, clock=clock)
        self._session = None

    def _current(self, *, starting=False):
        status = self.control.status(now=self.clock())
        current = status["current"]
        if (
            (not starting and status["online_status"] != "online")
            or status["stop_requested"]
            or not current
            or current["task_id"] != self.binding.task_id
            or current["run_id"] != self.binding.run_id
        ):
            raise ValueError("online active run required")
        return current

    @contextmanager
    def _checked(self):
        # Serialize offer changes with command delivery using the public store context.
        with self.control.store.write() as db:
            current = self._current()
            source = LocalSource(db)
            source.check_available()
            offer = source.observe(self.control.key[0], self.binding.task_id)
            receipt = MockExecutor(db).inspect(self.binding.run_id)
            if (
                not offer
                or offer.grant != "active"
                or not offer.permits(*self.control.key)
                or offer.branch != current["branch"]
                or not receipt
                or receipt.state != "running"
            ):
                raise ValueError("unverified active assignment")
            yield

    def _manifest(self):
        data = json.loads((self._root / "binding.json").read_text(encoding="utf-8"))
        first = data.pop("first")
        if data != {"schema_version": 1, **asdict(self.binding)}:
            raise ValueError("binding mismatch")
        if first is not None:
            return Command(target=Target(**first.pop("target")), **first)
        return None

    def _save(self, first):
        data = {"schema_version": 1, **asdict(self.binding), "first": first}
        tmp = self._root / "binding.tmp"
        tmp.write_text(json.dumps(data), encoding="utf-8")
        tmp.replace(self._root / "binding.json")

    @contextmanager
    def _operation(self):
        if self._session is None:
            raise ValueError("bridge closed")
        with self._checked():
            yield self._session

    @contextmanager
    def open(self, *, create=False):
        """Hold the Host process lock. Entering never polls or advances a run."""
        self._current(starting=True)
        if not create:
            self._manifest()
        with self._host.session():
            with self._checked():
                pass
            path = self._root / "session.db"
            if create:
                self._root.mkdir(parents=True, exist_ok=False)
                self._save(None)
                self._session = LocalSession.create(path, self.binding.target)
            else:
                self._manifest()
                self._session = LocalSession(path, self.binding.target)
            try:
                yield self
            finally:
                self._session = None

    def send(self, cmd: Command, *, leader_online=True, lose_receipt=False):
        if cmd.target != self.binding.target or cmd.action not in ("pause", "resume"):
            raise ValueError("expected bound pause or resume")
        with self._lock, self._operation() as session:
            # LocalSession.snapshot reports live session state for any issued ID.
            # Save the first lookup key before delivery, never replace it on retries.
            if self._manifest() is None:
                self._save(asdict(cmd))
            session.issue(cmd, leader_online=leader_online)
            return session.deliver(cmd, lose_receipt=lose_receipt)

    def retry_sync(self, cmd: Command, *, leader_online=True):
        with self._lock, self._operation() as session:
            return session.retry_sync(cmd, leader_online=leader_online)

    def verify(self, cmd: Command):
        with self._lock, self._operation() as session:
            return session.reconcile(cmd)

    def snapshot(self, cmd: Command):
        if self._session is None:
            raise ValueError("bridge closed")
        return self._session.snapshot(cmd)

    def step(self) -> bool:
        """One explicit mock tick. Never poll while a pause is unresolved."""
        with self._lock:
            with self._operation() as session:
                first = self._manifest()
                if first and session.snapshot(first)["session_state"] != "running":
                    return False
                before = self._current()["steps_done"]
            if not self._host.poll():
                return False
            with self.control.store.write() as db:
                receipt = MockExecutor(db).inspect(self.binding.run_id)
                return receipt is not None and receipt.steps_done > before
