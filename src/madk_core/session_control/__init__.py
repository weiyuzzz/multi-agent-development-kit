"""Offline model for one already-authorized running assignment."""

from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from threading import Lock


@dataclass(frozen=True)
class Target:
    project_id: str
    agent_id: str
    assignment_id: str
    session_id: str

    def __post_init__(self):
        if any(not isinstance(v, str) or not v.strip() for v in asdict(self).values()):
            raise ValueError("incomplete target")


@dataclass(frozen=True)
class Command:
    target: Target
    command_id: str
    channel: str
    action: str
    message: str = ""

    def __post_init__(self):
        if not isinstance(self.target, Target) or not isinstance(self.message, str):
            raise TypeError("invalid payload")
        if not isinstance(self.command_id, str) or not self.command_id.strip():
            raise ValueError("missing command_id")
        if self.channel not in ("direct", "leader"):
            raise ValueError("invalid channel")
        if not isinstance(self.action, str) or not self.action.strip():
            raise ValueError("missing action")


@dataclass(frozen=True)
class Receipt:
    command: Command
    issued_at: str
    worker: str
    leader: str
    attempts: int = 0
    decision: str | None = None


class Simulator:
    """Synthetic inbox and Worker. No transport, process or lease operations."""

    def __init__(self):
        self.leader_online = True
        self.inbox: dict[str, Command] = {}
        self.executions: list[Command] = []
        self.results: dict[str, str] = {}

    def notify(self, command: Command) -> str:
        if not self.leader_online:
            return "failed"
        self.inbox[command.command_id] = command
        return "synced"

    def execute(self, command: Command, result: str):
        self.executions.append(command)
        self.results[command.command_id] = result


REVIEW = {"expand_scope", "change_permissions", "high_risk"}
SUPPORTED = REVIEW | {"append", "pause", "resume"}


class Control:
    """Serialize Worker operations, allowing Leader retries for any earlier command."""

    def __init__(self, target: Target):
        self.target = target
        self.sim = Simulator()
        self.state = "running"
        self._lock = Lock()
        self._records: dict[str, Receipt] = {}
        self._pending: str | None = None

    def _lookup(self, cmd: Command) -> Receipt | None:
        if cmd.target != self.target:
            raise ValueError("target mismatch")
        record = self._records.get(cmd.command_id)
        if record and record.command != cmd:
            raise ValueError("command_id conflict")
        return record

    def _current(self, cmd: Command) -> Receipt:
        record = self._lookup(cmd)
        if not record:
            raise ValueError("unissued command")
        return record

    def _save(self, record: Receipt) -> Receipt:
        self._records[record.command.command_id] = record
        return record

    def _sync(self, record: Receipt) -> Receipt:
        if record.leader not in ("pending", "failed"):
            return record
        return self._save(
            replace(record, leader=self.sim.notify(record.command), attempts=record.attempts + 1)
        )

    def retry_sync(self, cmd: Command) -> Receipt:
        with self._lock:
            return self._sync(self._current(cmd))

    def issue(self, cmd: Command) -> Receipt:
        with self._lock:
            existing = self._lookup(cmd)
            if existing:
                return existing
            if self._pending or self.state == "unknown":
                raise ValueError("reconcile outstanding operation first")
            if cmd.action not in SUPPORTED:
                worker = "unsupported"
            elif (cmd.action == "resume") != (self.state == "paused"):
                worker = "rejected"
            elif cmd.action in REVIEW:
                worker = "awaiting_approval"
            else:
                worker = "sent"
            if worker in ("sent", "awaiting_approval"):
                self._pending = cmd.command_id
            if cmd.action == "pause" and worker == "sent":
                self.state = "pause_requested"
            record = Receipt(
                cmd,
                datetime.now(UTC).isoformat(),
                worker,
                "known" if cmd.channel == "leader" else "pending",
            )
            return self._sync(self._save(record))

    def decide(self, cmd: Command, decision: str) -> Receipt:
        with self._lock:
            record = self._current(cmd)
            if decision not in ("approve", "deny"):
                raise ValueError("invalid decision")
            if record.decision == decision:
                return record
            if record.worker != "awaiting_approval":
                raise ValueError("not awaiting approval")
            if decision == "deny":
                self._pending = None
            return self._save(
                replace(
                    record,
                    decision=decision,
                    worker="sent" if decision == "approve" else "rejected",
                )
            )

    def deliver(
        self, cmd: Command, *, result: str = "confirmed", lose_receipt: bool = False
    ) -> Receipt:
        """Simulate Worker processing and optional loss of its reply."""
        with self._lock:
            record = self._current(cmd)
            if record.worker != "sent":
                return record
            if result not in ("confirmed", "failed", "rejected"):
                raise ValueError("invalid result")
            self.sim.execute(cmd, result)
            if lose_receipt:
                return self._save(replace(record, worker="pending"))
            return self._accept(record, result)

    def timeout(self, cmd: Command) -> Receipt:
        with self._lock:
            record = self._current(cmd)
            if record.worker not in ("sent", "pending"):
                return record
            self.state = "unknown"
            return self._save(replace(record, worker="unknown"))

    def reconcile(self, cmd: Command) -> Receipt:
        """Read the original outcome without issuing or executing anything."""
        with self._lock:
            record = self._current(cmd)
            result = self.sim.results.get(cmd.command_id)
            if record.worker not in ("pending", "unknown") or result is None:
                return record
            return self._accept(record, result)

    def verify_not_executed(self, cmd: Command) -> Receipt:
        """Explicit mock evidence that the original delivery was cancelled before execution."""
        with self._lock:
            record = self._current(cmd)
            if record.worker != "unknown" or cmd.command_id in self.sim.results:
                raise ValueError("cannot establish non-execution")
            return self._accept(record, "cancelled")

    def _accept(self, record: Receipt, result: str) -> Receipt:
        action = record.command.action
        if action == "resume":
            paused = result != "confirmed"
        else:
            paused = action == "pause" and result == "confirmed"
        self.state = "paused" if paused else "running"
        self._pending = None
        return self._save(replace(record, worker=result))

    def snapshot(self, cmd: Command) -> dict:
        with self._lock:
            return dict(
                schema_version=1,
                **asdict(self._current(cmd)),
                session_state=self.state,
                lease="held",
            )
