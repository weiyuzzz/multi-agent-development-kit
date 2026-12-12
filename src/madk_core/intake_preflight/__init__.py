"""Local preflight and Git workspace preparation for simulated assignments."""

import hashlib
import json
import re
import sqlite3
import time
from collections.abc import Callable
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from ..errors import PolicyViolation
from ..github_adapter import _validate_assignment_packet
from ..worker_host.adapters import LocalSource, RecoverableError
from ..worker_host.store import HostControl, identity_key
from .git_checkout import CheckoutBlocked, check_source, clone, verify_checkout

_APPLICATION_ID = 0x4D414950
_TABLE = """
CREATE TABLE preparations (
    run_id TEXT PRIMARY KEY, binding TEXT NOT NULL, nonce TEXT NOT NULL, ready INTEGER NOT NULL
)
"""


@dataclass(frozen=True)
class LocalBinding:
    """Trusted fixture mapping and simulated authorization of one exact Git tip."""

    repository: str
    source: Path
    expected_commit: str


@dataclass(frozen=True)
class Decision:
    outcome: str
    reason: str | None = None
    run_id: str | None = None
    workspace: str | None = None

    def to_dict(self) -> dict:
        return {
            "schema_version": "1.0",
            "outcome": self.outcome,
            "reason": self.reason,
            "run_id": self.run_id,
            "workspace": self.workspace,
        }


class IntakePreflight:
    """Prepare or explicitly re-check a local workspace without dispatching a task."""

    def __init__(
        self, root: str | Path, control: HostControl, *, clock: Callable[[], float] = time.time
    ):
        self.root = Path(root).resolve()
        self.control = control
        self.clock = clock
        host_root = self.control.store.root
        if self.root.is_relative_to(host_root) or host_root.is_relative_to(self.root):
            raise ValueError("The preflight and Host state directories must be separate")
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "preflight.sqlite3"
        if self.path.is_symlink():
            raise ValueError("The Intake Preflight database path is redirected")
        with self._transaction() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            application = db.execute("PRAGMA application_id").fetchone()[0]
            if (application, version) == (_APPLICATION_ID, 1):
                return
            if application or version or db.execute("SELECT 1 FROM sqlite_master").fetchone():
                raise ValueError("Expected a dedicated Intake Preflight database")
            db.execute(_TABLE)
            db.execute(f"PRAGMA application_id = {_APPLICATION_ID}")
            db.execute("PRAGMA user_version = 1")

    @contextmanager
    def _transaction(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    def prepare(self, packet: dict, binding: LocalBinding) -> Decision:
        """Record one preparation attempt and clone into a newly created directory."""
        return self._run(packet, binding, reconcile=False)

    def reconcile(self, packet: dict, binding: LocalBinding) -> Decision:
        """Revalidate the recorded directory and its pinned checkout without changing it."""
        return self._run(packet, binding, reconcile=True)

    def _run(self, packet, binding, *, reconcile):
        run_id = None
        try:
            source = self._validate(packet, binding)
            project, worker = self.control.key
            task_id, branch = packet["assignment_id"], packet["branch"]
            run_id = identity_key(project, task_id)
            commit = binding.expected_commit.lower()
            self._check_gate(project, worker, task_id, branch)
            check_source(source, branch, commit)
            workspace = self.root / "workspaces" / run_id
            if workspace.parent.resolve() != workspace.parent:
                raise CheckoutBlocked("workspace_redirected")
            fingerprint = self._fingerprint(packet, source, commit)

            with self._transaction() as db:
                saved = db.execute(
                    "SELECT binding, nonce, ready FROM preparations WHERE run_id = ?", (run_id,)
                ).fetchone()
                if saved is not None and saved[0] != fingerprint:
                    raise CheckoutBlocked("delivery_conflict")
                if reconcile:
                    if saved is None:
                        raise CheckoutBlocked("preparation_missing")
                    nonce = saved[1]
                else:
                    if saved is not None:
                        if saved[2]:
                            return Decision("duplicate", run_id=run_id)
                        raise CheckoutBlocked("reconciliation_required")
                    nonce = uuid4().hex
                    db.execute(
                        "INSERT INTO preparations VALUES (?, ?, ?, 0)", (run_id, fingerprint, nonce)
                    )

            checkout = workspace / "checkout"
            if not reconcile:
                self._create_workspace(workspace, nonce)
                clone(source, checkout, branch)
            self._verify_marker(workspace, nonce)
            verify_checkout(checkout, source, branch, commit)
            check_source(source, branch, commit)
            self._check_gate(project, worker, task_id, branch)
            with self._transaction() as db:
                db.execute("UPDATE preparations SET ready = 1 WHERE run_id = ?", (run_id,))
            return Decision(
                "reconciled" if reconcile else "prepared", run_id=run_id, workspace=str(checkout)
            )
        except CheckoutBlocked as exc:
            return Decision("blocked", reason=str(exc), run_id=run_id)
        except OSError:
            return Decision("blocked", reason="workspace_io_error", run_id=run_id)

    def _validate(self, packet, binding):
        try:
            _validate_assignment_packet(packet)
        except (PolicyViolation, TypeError):
            raise CheckoutBlocked("invalid_packet") from None
        project, worker = self.control.key
        if packet["project_id"] != project:
            raise CheckoutBlocked("wrong_project")
        if packet.get("preferred_worker_agent_id") != worker:
            raise CheckoutBlocked("wrong_worker")
        if packet["assignment_type"] != "active":
            raise CheckoutBlocked("active_packet_required")
        if packet["issue_ref"].split("#", 1)[0].lower() != binding.repository.lower():
            raise CheckoutBlocked("wrong_repository")
        if not isinstance(binding.expected_commit, str) or not re.fullmatch(
            r"(?:[a-fA-F0-9]{40}|[a-fA-F0-9]{64})", binding.expected_commit
        ):
            raise CheckoutBlocked("expected_commit_required")
        source = Path(binding.source).resolve()
        if (
            not source.is_dir()
            or source.is_relative_to(self.root)
            or self.root.is_relative_to(source)
            or source.is_relative_to(self.control.store.root)
            or self.control.store.root.is_relative_to(source)
        ):
            raise CheckoutBlocked("source_repository_mismatch")
        return source

    def _check_gate(self, project, worker, task_id, branch):
        status = self.control.status(self.clock())
        if status["online_status"] != "online":
            raise CheckoutBlocked("host_unavailable")
        if not status["accepting"] or status["stop_requested"]:
            raise CheckoutBlocked("intake_paused")
        if status["current"] is not None:
            raise CheckoutBlocked("host_occupied")
        if status["execution_state"] != "idle":
            raise CheckoutBlocked("host_unreconciled")
        reserved = status["reserved"]
        if reserved and reserved["task_id"] == task_id:
            raise CheckoutBlocked("reserved_offer")
        if any(task["task_id"] == task_id for task in status["history"]):
            raise CheckoutBlocked("host_already_processed")

        with closing(self.control.store.connect()) as db:
            db.execute("BEGIN")
            source = LocalSource(db)
            try:
                source.check_available()
            except RecoverableError:
                raise CheckoutBlocked("source_unavailable") from None
            offer = source.observe(project, task_id)
        if offer is None:
            raise CheckoutBlocked("authorization_mismatch")
        if offer.branch != branch or offer.observed_branch != branch:
            raise CheckoutBlocked("branch_drift")
        if not offer.permits(project, worker):
            raise CheckoutBlocked("authorization_mismatch")
        if offer.grant != "active":
            raise CheckoutBlocked("reserved_offer")

    @staticmethod
    def _fingerprint(packet, source, commit):
        evidence = json.dumps([packet, str(source), commit], sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(evidence.encode()).hexdigest()

    @staticmethod
    def _create_workspace(workspace, nonce):
        workspace.parent.mkdir(mode=0o700, exist_ok=True)
        if workspace.parent.resolve() != workspace.parent:
            raise CheckoutBlocked("workspace_redirected")
        try:
            workspace.mkdir(mode=0o700)
        except FileExistsError:
            raise CheckoutBlocked("workspace_exists") from None
        with (workspace / "preflight-owner").open("x", encoding="ascii") as marker:
            marker.write(nonce)

    @staticmethod
    def _verify_marker(workspace, nonce):
        marker = workspace / "preflight-owner"
        if workspace.resolve() != workspace or marker.is_symlink() or not marker.is_file():
            raise CheckoutBlocked("workspace_unverified")
        with marker.open(encoding="ascii", errors="replace") as source:
            if source.read(len(nonce) + 1) != nonce:
                raise CheckoutBlocked("workspace_unverified")
