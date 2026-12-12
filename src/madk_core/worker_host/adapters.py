"""Redelivery and execution receipts for the local pilot."""

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


class RecoverableError(Exception):
    """An adapter failure that may resolve on a subsequent poll."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Offer:
    project: str
    task_id: str
    worker: str
    branch: str
    owner: str
    observed_branch: str
    authorized: bool = True
    grant: str = "active"
    steps: int = 5
    revoked: bool = False
    conflict: bool = False

    def permits(self, project: str, worker: str) -> bool:
        return (
            self.project == project
            and self.worker == self.owner == worker
            and self.branch == self.observed_branch
            and self.authorized
            and not self.revoked
            and not self.conflict
        )


class AssignmentSource(Protocol):
    def check_available(self) -> None: ...
    def assigned_to(self, project: str, worker: str) -> list[Offer]: ...
    def observe(self, project: str, task_id: str) -> Offer | None: ...


@dataclass(frozen=True)
class Receipt:
    state: str
    steps_done: int


class Executor(Protocol):
    def inspect(self, run_id: str) -> Receipt | None: ...
    def start(self, run_id: str, workspace: Path, steps: int) -> Receipt: ...
    def advance(self, run_id: str) -> Receipt: ...
    def cancel(self, run_id: str) -> Receipt: ...


class LocalSource:
    def __init__(self, db: sqlite3.Connection):
        self.db = db

    def check_available(self) -> None:
        if not self.db.execute("SELECT online FROM mock_source").fetchone()[0]:
            raise RecoverableError("source_unavailable")

    @staticmethod
    def _offer(row: sqlite3.Row) -> Offer:
        fields = dict(row)
        if fields.pop("activated"):
            fields["grant"] = "active"
        return Offer(**fields)

    def assigned_to(self, project: str, worker: str) -> list[Offer]:
        rows = self.db.execute(
            "SELECT * FROM mock_offers WHERE project = ? AND worker = ? ORDER BY rowid",
            (project, worker),
        )
        return [self._offer(row) for row in rows]

    def observe(self, project: str, task_id: str) -> Offer | None:
        row = self.db.execute(
            "SELECT * FROM mock_offers WHERE project = ? AND task_id = ?", (project, task_id)
        ).fetchone()
        return self._offer(row) if row is not None else None


class MockExecutor:
    """Advance a durable counter. No subprocess or network call is needed."""

    def __init__(self, db: sqlite3.Connection):
        self.db = db

    def inspect(self, run_id: str) -> Receipt | None:
        row = self.db.execute(
            "SELECT state, steps_done FROM mock_receipts WHERE run_id = ?", (run_id,)
        ).fetchone()
        return Receipt(*row) if row is not None else None

    def start(self, run_id: str, workspace: Path, steps: int) -> Receipt:
        try:
            workspace.mkdir(parents=True, exist_ok=True)
            if workspace.resolve() != workspace:
                raise RecoverableError("workspace_redirected")
        except OSError as exc:
            raise RecoverableError("workspace_unavailable") from exc
        self.db.execute(
            "INSERT INTO mock_receipts (run_id, steps, steps_done, state)"
            " VALUES (?, ?, 0, 'running')",
            (run_id, steps),
        )
        return Receipt("running", 0)

    def advance(self, run_id: str) -> Receipt:
        self.db.execute(
            """
            UPDATE mock_receipts SET steps_done = steps_done + 1,
                state = CASE WHEN steps_done + 1 = steps THEN 'completed' ELSE state END
            WHERE run_id = ? AND state = 'running'
            """,
            (run_id,),
        )
        return self._require_receipt(run_id)

    def cancel(self, run_id: str) -> Receipt:
        self.db.execute(
            "UPDATE mock_receipts SET state = 'revoked' WHERE run_id = ? AND state = 'running'",
            (run_id,),
        )
        return self._require_receipt(run_id)

    def _require_receipt(self, run_id: str) -> Receipt:
        receipt = self.inspect(run_id)
        if receipt is None:
            raise RecoverableError("execution_receipt_missing")
        return receipt
