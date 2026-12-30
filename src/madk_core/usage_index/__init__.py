"""Local, rebuildable MADK account usage index."""

import json
import sqlite3
from collections.abc import Iterable
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path

from ..errors import ConflictError
from ..models import utc_now
from .projection import project_usage, text

_APPLICATION_ID = 0x4D414455
_TABLES = (
    """
    CREATE TABLE projects (
        project_id TEXT PRIMARY KEY, cursor INTEGER NOT NULL DEFAULT 0, head_revision INTEGER,
        last_synced_at TEXT, available INTEGER NOT NULL DEFAULT 0
    )
    """,
    """
    CREATE TABLE events (
        project_id TEXT NOT NULL, revision INTEGER NOT NULL, event_id TEXT NOT NULL,
        idempotency_key TEXT NOT NULL, body TEXT NOT NULL,
        PRIMARY KEY (project_id, revision),
        UNIQUE (project_id, event_id),
        UNIQUE (project_id, idempotency_key)
    )
    """,
    """
    CREATE TABLE snapshots (
        project_id TEXT NOT NULL, revision INTEGER NOT NULL, last_event_id TEXT,
        bindings TEXT NOT NULL, PRIMARY KEY (project_id, revision)
    )
    """,
)


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def utc_time(value):
    """Validate sync input before comparing or storing a UTC timestamp."""
    if not isinstance(value, str):
        raise TypeError("Timestamp must be a timezone-aware ISO 8601 string")
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() is None:
        raise ValueError("Timestamp must include its UTC offset")
    try:
        normalized = parsed.astimezone(UTC)
    except OverflowError:
        # A valid local date can fall outside years 1..9999 after offset conversion.
        raise ValueError("Timestamp outside the supported UTC range") from None
    return normalized.isoformat(timespec="microseconds").replace("+00:00", "Z")


def _revision(value):
    if type(value) is not int or not 0 <= value < 2**63:
        raise ValueError("Revision must be a non-negative SQLite integer")
    return value


def _project(project_id):
    if not text(project_id) or project_id == "_global":
        raise ValueError("A Project Ownership Event stream needs a project ID")


def _event(project, revision, event):
    if not isinstance(event, dict) or event.get("project_id") != project:
        raise ValueError("Event belongs to a different project or has an invalid envelope")
    for key in (
        "event_id",
        "idempotency_key",
        "event_type",
        "aggregate_type",
        "aggregate_id",
        "actor_id",
    ):
        if not text(event.get(key)):
            raise ValueError(f"Invalid Ownership Event field: {key}")
    if event.get("schema_version") != "1.0" or not isinstance(event.get("payload"), dict):
        raise ValueError("Invalid Ownership Event version or payload")
    expected = event.get("expected_revision")
    if expected is not None and _revision(expected) != revision - 1:
        raise ValueError("Ownership Event expected_revision does not match its position")
    utc_time(event.get("occurred_at"))
    utc_time(event.get("recorded_at"))


def _snapshot(project, snapshot):
    if not isinstance(snapshot, dict):
        raise TypeError("Expected a Project snapshot object")
    identified = "project_id" in snapshot
    if (identified or "through_revision" in snapshot) and snapshot.get("project_id") != project:
        raise ValueError("Project snapshot must identify the same project")
    if snapshot.get("schema_version") != "1.0":
        raise ValueError("Unsupported project snapshot version")
    anchor = None
    if "through_revision" in snapshot:
        revision = _revision(snapshot["through_revision"])
        anchor = snapshot.get("last_event_id")
        state = snapshot.get("state")
        if (
            snapshot.get("source_storage_version") != "2.0"
            or _revision(snapshot.get("event_count")) != revision
            or (not text(anchor) if revision else anchor is not None)
            or not isinstance(state, dict)
        ):
            raise ValueError("Invalid immutable Ownership Event snapshot")
    else:
        revision, state = _revision(snapshot.get("revision")), snapshot
    if state.get("project_id", project) != project or state.get("revision", revision) != revision:
        raise ValueError("Snapshot state conflicts with its project or revision")
    leases = state.get("leases", [])
    if not isinstance(leases, list):
        raise TypeError("Snapshot leases must be an array")
    bindings = {}
    for lease in leases:
        fields = ("lease_id", "assignment_id", "session_id", "account_id", "agent_id")
        if (
            not isinstance(lease, dict)
            or lease.get("project_id", project if identified else None) != project
            or not all(text(lease.get(key)) for key in fields)
            or lease["lease_id"] in bindings
        ):
            raise ValueError("Invalid, duplicate or cross-project lease in project snapshot")
        bindings[lease["lease_id"]] = {key: lease[key] for key in fields}
    return revision, anchor, _json([bindings[key] for key in sorted(bindings)])


class UsageIndex:
    """An offline inbox and read model backed by a dedicated local SQLite file."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        with self._write() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            application = db.execute("PRAGMA application_id").fetchone()[0]
            if (application, version) == (_APPLICATION_ID, 1):
                return
            if application or version or db.execute("SELECT 1 FROM sqlite_master").fetchone():
                raise ValueError("Expected a dedicated version 1 usage index database")
            for statement in _TABLES:
                db.execute(statement)
            db.execute(f"PRAGMA application_id = {_APPLICATION_ID}")
            db.execute("PRAGMA user_version = 1")

    @contextmanager
    def _write(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    def ingest(
        self,
        project: str,
        events: Iterable[tuple[int, dict]],
        *,
        through_revision: int,
        synced_at: str,
        snapshot: dict | None = None,
    ) -> None:
        """Store events at 1-based project revisions and advance the contiguous cursor."""
        _project(project)
        head = _revision(through_revision)
        timestamp = utc_time(synced_at)
        with self._write() as db:
            db.execute("INSERT OR IGNORE INTO projects (project_id) VALUES (?)", (project,))
            cursor, previous_head, previous_sync, was_available = db.execute(
                "SELECT cursor, head_revision, last_synced_at, available FROM projects WHERE project_id = ?",
                (project,),
            ).fetchone()
            for revision, event in events:
                if not 1 <= _revision(revision) <= head:
                    raise ValueError("Event position lies outside the observed project head")
                _event(project, revision, event)
                self._store_event(db, project, revision, event)
            if snapshot is not None:
                rev, anchor, body = _snapshot(project, snapshot)
                if rev > head:
                    raise ValueError("Snapshot revision exceeds the observed project head")
                self._store_snapshot(db, project, rev, anchor, body)
            for (revision,) in db.execute(
                "SELECT revision FROM events WHERE project_id = ? AND revision > ? ORDER BY revision",
                (project, cursor),
            ):
                if revision != cursor + 1:
                    break
                cursor = revision
            # A replay can fill a gap, but only an observation of the highest
            # revision can date that head or bring an offline project back.
            if previous_head is not None and head < previous_head:
                head, timestamp, available = previous_head, previous_sync, was_available
            else:
                available = 1
                if head == previous_head:
                    timestamp = max(timestamp, previous_sync or "")
            db.execute(
                """
                UPDATE projects SET cursor = ?, head_revision = ?, last_synced_at = ?, available = ?
                WHERE project_id = ?
                """,
                (cursor, head, timestamp, available, project),
            )

    def _store_event(self, db, project, revision, event):
        event_id, key, body = event["event_id"], event["idempotency_key"], _json(event)
        existing = db.execute(
            """
            SELECT revision, body FROM events WHERE project_id = ?
            AND (revision = ? OR event_id = ? OR idempotency_key = ?)
            """,
            (project, revision, event_id, key),
        ).fetchall()
        if existing == [(revision, body)]:
            return
        if existing:
            raise ConflictError(f"Conflicting Ownership Event in {project} at revision {revision}")
        db.execute(
            "INSERT INTO events VALUES (?, ?, ?, ?, ?)", (project, revision, event_id, key, body)
        )

    def _store_snapshot(self, db, project, revision, anchor, bindings):
        existing = db.execute(
            "SELECT last_event_id, bindings FROM snapshots WHERE project_id = ? AND revision = ?",
            (project, revision),
        ).fetchone()
        if existing is None:
            db.execute(
                "INSERT INTO snapshots VALUES (?, ?, ?, ?)", (project, revision, anchor, bindings)
            )
        else:
            old_anchor, old_bindings = existing
            if bindings != old_bindings or (old_anchor and anchor and old_anchor != anchor):
                raise ConflictError(
                    f"Conflicting project snapshot in {project} at revision {revision}"
                )

    def matches_history(
        self,
        expected: Iterable[tuple[str, int, str]],
        *,
        in_flight: Iterable[tuple[str, int, str]] = (),
    ) -> bool:
        """Compare ordered canonical event rows, including events beyond a gap.

        A coordinator recovering a two-database write may still be missing rows
        from the one batch that could already have committed here.
        """
        stream = iter(expected)
        wanted = next(stream, None)
        batch = None
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("BEGIN")
            for row in db.execute(
                "SELECT project_id, revision, body FROM events ORDER BY project_id, revision"
            ):
                if row == wanted:
                    wanted = next(stream, None)
                    continue
                if batch is None:
                    batch = set(in_flight)
                if row not in batch:
                    return False
            if wanted is not None:
                return False
            # An interrupted ingest committed either all of its events or none.
            # The extra lookups only run when the index is ahead of the inbox.
            return batch is None or all(
                db.execute(
                    "SELECT 1 FROM events WHERE project_id=? AND revision=? AND body=?", item
                ).fetchone()
                for item in batch
            )

    def mark_unavailable(self, project: str) -> None:
        _project(project)
        with self._write() as db:
            db.execute("INSERT OR IGNORE INTO projects (project_id) VALUES (?)", (project,))
            db.execute("UPDATE projects SET available = 0 WHERE project_id = ?", (project,))

    def report(self, *, generated_at: str | None = None, project: str | None = None) -> dict:
        """Return protocol usage plus offline diagnostics, optionally scoped to one project."""
        now = utc_time(utc_now() if generated_at is None else generated_at)
        if project is not None:
            _project(project)
        usage, projects, findings = [], [], []
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("BEGIN")
            rows = db.execute(
                """
                SELECT project_id, cursor, head_revision, last_synced_at, available FROM projects
                WHERE ? IS NULL OR project_id = ? ORDER BY project_id
                """,
                (project, project),
            )
            for project_id, cursor, head, last_sync, available in rows:
                events, snapshots, mismatches = self._inputs(db, project_id, cursor)
                active, issues = project_usage(project_id, events, snapshots)
                cursor_event = events[-1]["event_id"] if events else None
                usage.extend(
                    dict(
                        row,
                        acquired_at=utc_time(row["acquired_at"]),
                        project_revision=cursor,
                        last_project_event_id=cursor_event,
                        last_synced_at=last_sync,
                    )
                    for row in active
                )
                status = "offline" if not available else "current"
                if available and cursor < head:
                    status = "gap"
                projects.append(
                    {
                        "project_id": project_id,
                        "cursor": cursor,
                        "head_revision": head,
                        "last_synced_at": last_sync,
                        "status": status,
                    }
                )
                findings.extend(mismatches)
                findings.extend(issues)
        return {
            "schema_version": "1.0",
            "usage": {
                "schema_version": "1.0",
                "revision": sum(row["cursor"] for row in projects),
                "generated_at": now,
                "active_usage": usage,
            },
            "projects": projects,
            "findings": findings,
        }

    def _inputs(self, db, project, cursor):
        events = [
            json.loads(body)
            for (body,) in db.execute(
                "SELECT body FROM events WHERE project_id = ? AND revision <= ? ORDER BY revision",
                (project, cursor),
            )
        ]
        snapshots, mismatches = [], []
        for revision, anchor, bindings in db.execute(
            """
            SELECT revision, last_event_id, bindings FROM snapshots
            WHERE project_id = ? AND revision <= ? ORDER BY revision
            """,
            (project, cursor),
        ):
            if anchor is not None and anchor != events[revision - 1]["event_id"]:
                mismatches.append(
                    {
                        "code": "snapshot_anchor_mismatch",
                        "project_id": project,
                        "revision": revision,
                    }
                )
            else:
                snapshots.append(json.loads(bindings))
        return events, snapshots, mismatches
