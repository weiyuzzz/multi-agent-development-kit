"""Private, per-project counter ledger. Never authorizes scheduling or quota changes."""

import csv
import errno
import json
import os
import re
import sqlite3
import tempfile
from collections import Counter
from contextlib import contextmanager, suppress
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

from ..issue_ref import issue_key
from ..overview.trace import _links, _load, _unique, trace

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
PARTS = ("input", "cache_read", "cache_write", "output", "reasoning")
RATES = ("input", "cache_read", "cache_write", "output")
STAGES = ("execution", "rework", "review", "handoff")
_KEYS = {
    "project_id",
    "counter_id",
    "epoch",
    "origin",
    "model",
    "observed_at",
    "stage",
    "session_id",
    "assignment_id",
    "total",
    "components",
}
DDL = """
CREATE TABLE scope(project TEXT PRIMARY KEY, version INTEGER NOT NULL);
CREATE TABLE tips(
    stream TEXT PRIMARY KEY, stamp TEXT NOT NULL, sample TEXT NOT NULL
);
CREATE TABLE increments(
    id INTEGER PRIMARY KEY, stream TEXT NOT NULL, stamp TEXT NOT NULL,
    issue TEXT, attempt TEXT, stage TEXT, model TEXT NOT NULL, quantity INTEGER NOT NULL,
    components TEXT, reason TEXT NOT NULL, UNIQUE(stream,stamp)
);
CREATE TABLE prices(version TEXT PRIMARY KEY, rates TEXT NOT NULL);
"""


def bindings(project, repository, file):
    """Join to verified D05 evidence only. No directory or session-name heuristics."""
    result = trace(project, repository)
    if result["project_id"] != project["project_id"]:
        raise ValueError
    records = _load(file, project, repository)
    tasks = {t["assignment_id"]: t for t in project["assignments"]}
    sessions = {s["session_id"]: s for s in project["sessions"]}
    links = _links(records, tasks, sessions, datetime.now(UTC))
    return {
        (project["project_id"], aid, sid, link["thread_id"]): link["issue_ref"]
        for (aid, sid), link in links.items()
    }


def local_sample(observation, *, counter_id, epoch, model, assignment_id, stage):
    """Accept an explicitly supplied local_usage observation without opening a rollout."""
    if observation["unit"] != "tokens" or observation["source"] != "local-estimate":
        raise ValueError("Expected local usage observation")
    return {
        "project_id": observation["project_id"],
        "session_id": observation["session_id"],
        "counter_id": counter_id,
        "epoch": epoch,
        "model": model,
        "origin": "local",
        "assignment_id": assignment_id,
        "stage": stage,
        "observed_at": observation["observed_at"],
        "total": observation["value"],
        "components": None,
    }


def _number(n):
    return type(n) is int and 0 <= n < 2**63


def _stamp(value):
    if type(value) is not str or "T" not in value:
        raise ValueError
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError
    return dt.astimezone(UTC).isoformat(timespec="microseconds")


def _valid_parts(parts, total, *, increment=False):
    if (
        type(parts) is not dict
        or set(parts) != set(PARTS)
        or not all(map(_number, parts.values()))
        or parts["reasoning"] > parts["output"]
    ):
        return False
    if increment:
        # Stored deltas have already deducted the two cache subsets from input.
        return sum(parts[k] for k in RATES) == total
    return (
        parts["input"] + parts["output"] == total
        and parts["cache_read"] + parts["cache_write"] <= parts["input"]
    )


def _difference(old, new, delta):
    if old is None or new is None:
        return None
    parts = {k: new[k] - old[k] for k in PARTS}
    if not _valid_parts(parts, delta):
        return None
    parts["input"] -= parts["cache_read"] + parts["cache_write"]
    # Reasoning is an output subset, never an extra billed component.
    return json.dumps(parts)


def _validate(row, project):
    if (
        type(row) is not dict
        or set(row) != _KEYS
        or row["project_id"] != project
        or row["origin"] not in ("local", "receipt", "hub", "goal")
        or row["stage"] not in STAGES
        or not _number(row["total"])
        or not all(
            type(row[k]) is str and _ID.fullmatch(row[k])
            for k in ("counter_id", "epoch", "model", "session_id", "assignment_id")
        )
        or (row["components"] is not None and not _valid_parts(row["components"], row["total"]))
    ):
        raise ValueError("Invalid cumulative measurement")


class LedgerConflict(ValueError):
    """Existing streams cannot be reconciled without the original observations."""


# The four v1 definitions are unchanged. Never run schema creation on an existing file.
_TABLES = tuple(sql.strip() for sql in DDL.split(";") if sql.strip())
_EXPECTED = {" ".join(sql.split()) for sql in _TABLES}


def _check_scope(db, project):
    definitions = db.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name NOT GLOB 'sqlite_*'"
    )
    if {" ".join(sql.split()) for (sql,) in definitions} != _EXPECTED:
        raise LedgerConflict("Incomplete ledger schema. Rebuild from verified inputs.")
    if db.execute("SELECT project,version FROM scope").fetchall() != [(project, 1)]:
        raise LedgerConflict("Wrong ledger scope or version. Check the original database.")


def _check_projection(db, project):
    """Check the same snapshot the caller will consume. A missing suffix needs external evidence."""
    _check_scope(db, project)
    # IDs are assigned by SQLite, starting at one. This ledger never deletes increments.
    count, first, last = db.execute(
        "SELECT (SELECT count(*) FROM increments), (SELECT min(id) FROM increments), "
        "(SELECT max(id) FROM increments)"
    ).fetchone()
    if count and (first != 1 or last != count):
        raise LedgerConflict("Missing ledger increments. Rebuild from verified inputs.")
    if db.execute(
        "SELECT 1 FROM increments i LEFT JOIN tips t USING(stream) "
        "WHERE t.stream IS NULL OR i.stamp > t.stamp LIMIT 1"
    ).fetchone():
        raise LedgerConflict("Missing or outdated ledger baseline. Rebuild from verified inputs.")


def _stored_json(raw):
    try:
        return json.loads(raw, object_pairs_hook=_unique)
    except (TypeError, ValueError, RecursionError):
        raise LedgerConflict("Invalid ledger JSON. Rebuild from verified inputs.") from None


def _require_valid(condition):
    if not condition:
        raise LedgerConflict("Inconsistent ledger values. Rebuild from verified inputs.")


def _identifier(value):
    return isinstance(value, str) and _ID.fullmatch(value)


def _valid_rates(rates):
    return type(rates) is dict and all(
        _identifier(model)
        and type(values) is dict
        and set(values) == set(RATES)
        and all(map(_number, values.values()))
        for model, values in rates.items()
    )


def _counter_index(db):
    """Reconstruct source ownership from v1 tips inside the caller's transaction."""
    owners = {}
    latest = {}
    streams = {}
    for stream, stamp, raw in db.execute("SELECT stream,stamp,sample FROM tips"):
        labels = _stored_json(stream)
        _require_valid(
            isinstance(labels, list) and len(labels) == 3 and all(map(_identifier, labels))
        )
        counter, epoch, model = labels
        sample = _stored_json(raw)
        _require_valid(
            isinstance(sample, dict)
            and sample.get("origin") in ("local", "receipt", "hub", "goal")
            and _number(sample.get("total"))
            and "components" in sample
            and (
                sample["components"] is None or _valid_parts(sample["components"], sample["total"])
            )
        )
        origin = sample["origin"]
        streams[stream] = origin, model, sample["total"]
        key = counter, epoch
        if key in owners:
            raise LedgerConflict(
                "Conflicting model labels in ledger. Rebuild from verified inputs."
            )
        owners[key] = origin, model
        if counter not in latest or stamp > latest[counter][0]:
            latest[counter] = stamp, epoch
        elif stamp == latest[counter][0]:
            latest[counter] = stamp, None
    if any(epoch is None for _, epoch in latest.values()):
        raise LedgerConflict("Ambiguous counter epochs. Rebuild from verified inputs.")
    return owners, latest, streams


def _checked_increments(db):
    """Validate once as each report consumes its snapshot, including unmapped rows."""
    _, _, streams = _counter_index(db)
    for stream, stamp, issue, aid, stage, model, count, raw, reason in db.execute(
        "SELECT stream,stamp,issue,attempt,stage,model,quantity,components,reason "
        "FROM increments ORDER BY id"
    ):
        # _check_projection already established that every stream has a tip.
        origin, expected_model, remaining = streams[stream]
        _require_valid(model == expected_model and _number(count) and 0 < count <= remaining)
        # A nonzero baseline is legitimate. A negative remainder never is.
        streams[stream] = origin, model, remaining - count
        if reason == "attributed":
            _require_valid(
                isinstance(issue, str) and issue and _identifier(aid) and stage in STAGES
            )
        else:
            _require_valid(
                reason in ("unverified", "boundary")
                and issue is None
                and aid is None
                and stage is None
            )
        parts = None
        if raw is not None:
            parts = _stored_json(raw)
            _require_valid(_valid_parts(parts, count, increment=True))
        yield stamp, issue, aid, stage, model, count, parts, reason, origin


class Ledger:
    def __init__(self, path: Path, project: str, *, read_only=False):
        if not _ID.fullmatch(project) or path.is_symlink():
            raise ValueError("Bad ledger scope")
        self.project = project
        new_path = not read_only and not path.exists()
        mode = "ro" if read_only else "rwc" if new_path else "rw"
        self.db = sqlite3.connect(path.resolve().as_uri() + "?mode=" + mode, uri=True, timeout=15)
        try:
            with self.db:
                self.db.execute("BEGIN IMMEDIATE" if new_path else "BEGIN")
                if (
                    new_path
                    and not self.db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
                ):
                    # executescript would commit the transaction before running the DDL.
                    for statement in _TABLES:
                        self.db.execute(statement)
                    self.db.execute("INSERT INTO scope VALUES (?,1)", (project,))
                _check_scope(self.db, project)
        except Exception:
            self.db.close()
            raise

    def close(self):
        self.db.close()

    def ingest(self, readings, verified):
        counts = Counter()
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            _check_projection(self.db, self.project)
            owners, latest, _ = _counter_index(self.db)
            for row in readings:
                counts[self._record(row, verified, owners, latest)] += 1
        return dict(counts)

    def _record(self, row, verified, owners, latest):
        _validate(row, self.project)
        stamp = _stamp(row["observed_at"])
        counter, epoch, model = row["counter_id"], row["epoch"], row["model"]
        # A different label from a second source is not an independent contribution.
        owner = owners.get((counter, epoch))
        if owner:
            if owner[0] != row["origin"]:
                return "overlap"
            if owner[1] != model:
                raise ValueError("Counter model changed without a new epoch")
            if latest[counter][1] != epoch:
                return "retired"
        elif counter in latest and stamp <= latest[counter][0]:
            return "late"
        stream = json.dumps([counter, epoch, model])
        prior = self.db.execute(
            "SELECT stamp,sample FROM tips WHERE stream=?", (stream,)
        ).fetchone()
        current = {
            k: row[k]
            for k in ("stage", "assignment_id", "session_id", "total", "components", "origin")
        }
        key = (self.project, row["assignment_id"], row["session_id"], row["counter_id"])
        current["issue"] = verified.get(key)
        if prior:
            old_stamp, raw = prior
            old = json.loads(raw)
            if old.get("truncated"):
                return "needs_new_epoch"
            if stamp < old_stamp:
                return "late"
            # Compare verified references without changing either stored observation.
            same_issue = old["issue"] == current["issue"] or issue_key(old["issue"]) == issue_key(
                current["issue"]
            )
            delta = row["total"] - old["total"]
            if stamp == old_stamp:
                if same_issue and current == {**old, "issue": current["issue"]}:
                    return "duplicate"
                raise ValueError("Conflicting sample at the same time")
            if delta < 0:
                old["truncated"] = True
                self.db.execute(
                    "UPDATE tips SET sample=? WHERE stream=?", (json.dumps(old), stream)
                )
                return "needs_new_epoch"
            if delta:
                same = same_issue and all(
                    old[k] == current[k] for k in ("assignment_id", "session_id", "stage")
                )
                issue = current["issue"] if same else None
                reason = "attributed" if issue else ("unverified" if same else "boundary")
                parts = _difference(old["components"], current["components"], delta)
                self.db.execute(
                    "INSERT INTO increments(stream,stamp,issue,attempt,stage,model,quantity,"
                    "components,reason) VALUES (?,?,?,?,?,?,?,?,?)",
                    (
                        stream,
                        stamp,
                        issue,
                        row["assignment_id"] if issue else None,
                        row["stage"] if issue else None,
                        row["model"],
                        delta,
                        parts,
                        reason,
                    ),
                )
            outcome = "increment" if delta else "unchanged"
        else:
            outcome = "baseline"
        self.db.execute(
            "INSERT OR REPLACE INTO tips VALUES (?,?,?)", (stream, stamp, json.dumps(current))
        )
        owners[counter, epoch] = row["origin"], model
        latest[counter] = stamp, epoch
        return outcome

    def prices(self, version, rates):
        """Immutable integer nano-USD per token. An absent model remains unpriced."""
        if not _identifier(version) or not _valid_rates(rates):
            raise ValueError("Invalid rate card")
        raw = json.dumps(rates, sort_keys=True)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            _check_projection(self.db, self.project)
            self.db.execute("INSERT OR IGNORE INTO prices VALUES (?,?)", (version, raw))
            if self._prices(version) != rates:
                raise ValueError("Price version cannot be changed")

    def _prices(self, version):
        entry = self.db.execute("SELECT rates FROM prices WHERE version=?", (version,)).fetchone()
        if not entry:
            raise ValueError("Unknown price version")
        rates = _stored_json(entry[0])
        _require_valid(_valid_rates(rates))
        return rates

    def report(self, version=None, offset_minutes=0, *, redacted=True):
        with self.db:
            self.db.execute("BEGIN")
            _check_projection(self.db, self.project)
            return self._report(version, offset_minutes, redacted)

    def _report(self, version, offset_minutes, redacted):
        if type(offset_minutes) is not int or not -720 <= offset_minutes <= 840:
            raise ValueError("Invalid UTC offset")
        zone = timezone(timedelta(minutes=offset_minutes))
        if version is not None and not _identifier(version):
            raise ValueError("Invalid price version")
        rates = self._prices(version) if version is not None else {}
        groups = {}
        aliases = {}

        def label(prefix, value):
            if not redacted or value is None:
                return value
            table = aliases.setdefault(prefix, {})
            return table.setdefault(value, f"{prefix}-{len(table) + 1}")

        for stamp, issue, aid, stage, model, count, values, reason, _ in _checked_increments(
            self.db
        ):
            day = str(datetime.fromisoformat(stamp).astimezone(zone).date())
            issue = issue_key(issue)
            key = (day, issue, aid, stage, model, reason)
            if key not in groups:
                groups[key] = {
                    "day": day,
                    "issue": label("issue", issue),
                    "attempt": label("attempt", aid),
                    "stage": stage,
                    "model": label("model", model),
                    "reason": reason,
                    "tokens": 0,
                    "unknown_components": 0,
                    "api_nano_usd": 0,
                    **{k: 0 for k in PARTS},
                }
            group = groups[key]
            group["tokens"] += count
            if values is not None:
                for k in PARTS:
                    group[k] += values[k]
                if model in rates and group["api_nano_usd"] is not None:
                    group["api_nano_usd"] += sum(values[k] * rates[model][k] for k in RATES)
                else:
                    group["api_nano_usd"] = None
            else:
                group["unknown_components"] += count
                group["api_nano_usd"] = None
        return {
            "schema_version": 1,
            "offset_minutes": offset_minutes,
            "price_version": version,
            "total_tokens": sum(g["tokens"] for g in groups.values()),
            "unassigned_tokens": sum(g["tokens"] for g in groups.values() if not g["issue"]),
            "rows": list(groups.values()),
        }

    def export(self, path, version=None, offset_minutes=0):
        report = self.report(version, offset_minutes)
        if path.suffix not in (".json", ".csv"):
            raise ValueError("Choose CSV or JSON")
        with _new_export(path) as out:
            if path.suffix == ".json":
                json.dump(report, out, ensure_ascii=False, allow_nan=False)
                out.write("\n")
            else:
                fields = [
                    "price_version",
                    "offset_minutes",
                    "day",
                    "issue",
                    "attempt",
                    "stage",
                    "model",
                    "reason",
                    "tokens",
                    "unknown_components",
                    "api_nano_usd",
                    *PARTS,
                ]
                writer = csv.DictWriter(out, fieldnames=fields)
                writer.writeheader()
                for row in report["rows"]:
                    writer.writerow(
                        {**row, "price_version": version, "offset_minutes": offset_minutes}
                    )


@contextmanager
def _new_export(path):
    """Stage privately beside the destination and publish without overwriting a race winner."""
    if path.exists() or path.is_symlink():
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), path)
    pending = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf8",
            newline="",
            dir=path.parent,
            prefix=".madk-usage-",
            suffix=".tmp",
            delete=False,
        ) as out:
            pending = out.name
            yield out
            out.flush()
            os.fsync(out.fileno())
        if os.name == "nt":
            os.rename(pending, path)  # Windows refuses an existing destination.
            pending = None
        else:
            os.link(pending, path)  # POSIX rename would overwrite it.
    finally:
        if pending is not None:
            with suppress(OSError):
                os.unlink(pending)
