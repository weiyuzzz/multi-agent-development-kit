"""Durable local synchronization of exported Project Ownership Events."""

import json
import sqlite3
from collections.abc import Iterable
from contextlib import closing, contextmanager
from pathlib import Path

from ..enums import EventType
from ..errors import ConflictError
from ..models import utc_now
from ..quota import UnsupportedQuotaTime
from ..usage_index import UsageIndex
from . import suspension
from .projection import nonempty, quota_observation, quota_view, replay_project, utc_time
from .sources import bind_source

_APPLICATION_ID = 0x4D415253
_TABLES = (
    """
    CREATE TABLE jobs (
        job_id INTEGER PRIMARY KEY,
        project_id TEXT NOT NULL, action TEXT NOT NULL, data TEXT, state TEXT NOT NULL,
        error TEXT
    )
    """,
    """
    CREATE INDEX pending_jobs ON jobs (job_id) WHERE state = 'pending'
    """,
    """
    CREATE TABLE applied_events (
        project_id TEXT NOT NULL, revision INTEGER NOT NULL,
        body TEXT NOT NULL, accepted_at TEXT NOT NULL, PRIMARY KEY (project_id, revision)
    )
    """,
)


class HistoryMismatch(ValueError):
    """The inbox and the usage index cannot be reconciled by replay."""


class PendingSyncError(RuntimeError):
    """A report is unavailable until queued writes are reconciled."""


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _require_project(project):
    if not nonempty(project) or project == "_global":
        raise ValueError("Expected a Project Ownership Event stream")


class RegistrySync:
    """Coordinate a durable inbox and the existing UsageIndex in one local directory."""

    def __init__(self, root: str | Path):
        root = Path(root).resolve()
        root.mkdir(parents=True, exist_ok=True)
        self.path = root / "sync.sqlite3"
        usage_path = root / "usage.sqlite3"
        with self._transaction() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            application = db.execute("PRAGMA application_id").fetchone()[0]
            new = version == 0 and application == 0
            if new:
                if db.execute("SELECT 1 FROM sqlite_master").fetchone():
                    raise ValueError("Expected a dedicated Registry Sync directory")
                for statement in _TABLES:
                    db.execute(statement)
                db.execute(f"PRAGMA application_id = {_APPLICATION_ID}")
                db.execute("PRAGMA user_version = 1")
            elif application != _APPLICATION_ID or version not in (1, 2):
                raise ValueError("Unsupported Registry Sync database version")
            if (
                not usage_path.exists()
                and db.execute("SELECT 1 FROM jobs WHERE state = 'applied' LIMIT 1").fetchone()
            ):
                raise ValueError("Usage index cache is missing. Rebuild from the exported inputs.")
            self._usage = UsageIndex(usage_path)
            if new and self._usage.report()["projects"]:
                raise ValueError(
                    "Registry Sync inbox is missing. Rebuild from the exported inputs."
                )

    @contextmanager
    def _transaction(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    def enqueue(
        self,
        project: str,
        events: Iterable[tuple[int, dict]],
        *,
        through_revision: int,
        synced_at: str,
        snapshot: dict | None = None,
        repository_id: str | None = None,
    ) -> int:
        """Queue a batch. Only the trusted GitHub adapter supplies a verified repository ID."""
        _require_project(project)
        sync_time = utc_time(synced_at)
        positioned = list(events)
        legacy = []
        for revision, event in positioned:
            if not isinstance(event, dict) or event.get("project_id") != project:
                raise ValueError("Event must belong to the queued project")
            payload = event.get("payload")
            if not isinstance(payload, dict):
                raise TypeError("Expected an Ownership Event payload object")
            kind = event.get("event_type")
            if kind == EventType.MEMBERSHIP_ADDED and (
                event.get("aggregate_type") != "project_agent"
                or not nonempty(payload.get("account_id"))
            ):
                raise ValueError("Membership must identify its Project Agent and account")
            if kind == EventType.QUOTA_OBSERVED:
                try:
                    quota_observation(event, synced_at)
                except UnsupportedQuotaTime as exc:
                    if type(revision) is not int or not 0 < revision < 2**63:
                        raise
                    legacy.append((revision, _json(event), str(exc)))
        return self._queue(
            project,
            "ingest",
            {
                "events": positioned,
                "through_revision": through_revision,
                "synced_at": sync_time,
                "snapshot": snapshot,
            },
            repository_id=repository_id,
            legacy=legacy,
        )

    def enqueue_unavailable(self, project: str) -> int:
        _require_project(project)
        return self._queue(project, "unavailable", None)

    def _queue(self, project, action, content, *, repository_id=None, legacy=()):
        data = _json(content) if content is not None else None
        with self._transaction() as db:
            # Never let a newly submitted batch explain a pre-existing mismatch.
            self._check_history(db, self._first_pending(db))
            # Full-history pulls can repeat old observations. Only identical
            # committed events may bypass the stricter time check.
            for revision, body, reason in legacy:
                prior = db.execute(
                    "SELECT body FROM applied_events WHERE project_id=? AND revision=?",
                    (project, revision),
                ).fetchone()
                if prior != (body,):
                    raise UnsupportedQuotaTime(reason)
            if action == "ingest":
                bind_source(db, project, repository_id)
            return db.execute(
                "INSERT INTO jobs (project_id, action, data, state) VALUES (?, ?, ?, 'pending')",
                (project, action, data),
            ).lastrowid

    @staticmethod
    def _first_pending(db):
        return db.execute(
            """
            SELECT job_id, project_id, action, data FROM jobs
            WHERE state = 'pending' ORDER BY job_id LIMIT 1
            """
        ).fetchone()

    def has_pending(self) -> bool:
        """Cheap wake-up hint for the polling host, never a readiness check."""
        with self._transaction() as db:
            return self._pending(db)

    def recover(self) -> list[dict]:
        """Replay queued batches in acceptance order, including interrupted writes."""
        outcomes = []
        while True:
            with self._transaction() as db:
                queued = self._first_pending(db)
                # Only the first pending job can have committed in UsageIndex.
                # Check before replaying anything, then verify the settled pair.
                if not outcomes or queued is None:
                    self._check_history(db, queued)
                if queued is None:
                    return outcomes
                job_id, project, action, data = queued
                error = self._apply(db, project, action, data)
                state = "applied" if error is None else "rejected"
                db.execute(
                    "UPDATE jobs SET state = ?, error = ?, data = NULL WHERE job_id = ?",
                    (state, error, job_id),
                )
                outcomes.append(
                    {"job_id": job_id, "project_id": project, "state": state, "error": error}
                )

    def _apply(self, db, project, action, data):
        if action == "unavailable":
            self._usage.mark_unavailable(project)
            return None
        batch = json.loads(data)
        try:
            self._usage.ingest(project, **batch)
        except (ConflictError, ValueError, TypeError) as exc:
            return str(exc)
        # The UsageIndex transaction commits first. If interrupted here, the
        # durable job replays the identical batch before a report can be read.
        db.executemany(
            "INSERT OR IGNORE INTO applied_events VALUES (?, ?, ?, ?)",
            (
                (project, revision, _json(event), batch["synced_at"])
                for revision, event in batch["events"]
            ),
        )
        return None

    def suspension_audit(
        self,
        account: str,
        heads: Iterable[tuple[str, int, str]],
        *,
        generated_at: str | None = None,
    ) -> dict:
        """Compare an operator's project tips to local usage. Never issue clearance."""
        now = utc_now() if generated_at is None else generated_at
        with self._transaction() as db:
            self._require_settled(db)
            return suspension.report(db, self._usage, account, heads, now)

    def _check_history(self, db, queued=None):
        def in_flight():
            if queued is not None and queued[2] == "ingest":
                for revision, event in json.loads(queued[3])["events"]:
                    if type(revision) is int:
                        yield queued[1], revision, _json(event)

        rows = db.execute(
            "SELECT project_id, revision, body FROM applied_events ORDER BY project_id, revision"
        )
        if not self._usage.matches_history(rows, in_flight=in_flight()):
            raise HistoryMismatch(
                "Registry histories differ. Preserve both files and rebuild from verified inputs."
            )

    @staticmethod
    def _pending(db):
        return db.execute("SELECT 1 FROM jobs WHERE state = 'pending' LIMIT 1").fetchone() is not None

    def _require_settled(self, db):
        if self._pending(db):
            raise PendingSyncError("Queued batches must be recovered before reporting")
        self._check_history(db)

    def report(
        self, project: str, *, generated_at: str | None = None, local_quota: bool = False
    ) -> dict:
        """Return members, usage and redacted account quotas for one project."""
        _require_project(project)
        now = utc_time(utc_now() if generated_at is None else generated_at)
        with self._transaction() as db:
            self._require_settled(db)
            index = self._usage.report(generated_at=now)
            members = {}
            observations = []
            sync = {
                "project_id": project,
                "cursor": 0,
                "head_revision": None,
                "last_synced_at": None,
                "status": "unseen",
            }
            for source in index["projects"]:
                source_id = source["project_id"]
                events = (
                    (json.loads(body), accepted_at)
                    for body, accepted_at in db.execute(
                        """
                        SELECT body, accepted_at FROM applied_events
                        WHERE project_id = ? AND revision <= ? ORDER BY revision
                        """,
                        (source_id, source["cursor"]),
                    )
                )
                scoped_members, readings = replay_project(events)
                if not local_quota or source_id == project:
                    observations.extend(readings)
                if source_id == project:
                    members, sync = scoped_members, source
            accounts = {account for account, _ in members.values()}
            usage = [
                row
                for row in index["usage"]["active_usage"]
                if row["project_id"] == project
                and row["agent_id"] in members
                and row["account_id"] == members[row["agent_id"]][0]
            ]
        return {
            "schema_version": "1.0",
            "project_id": project,
            "generated_at": now,
            "sync": sync,
            "members": [
                {"agent_id": agent, "account_id": account, "status": status}
                for agent, (account, status) in sorted(members.items())
            ],
            "quotas": quota_view(observations, accounts),
            "usage": dict(index["usage"], revision=sync["cursor"], active_usage=usage),
        }
