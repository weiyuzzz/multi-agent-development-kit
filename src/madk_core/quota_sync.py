"""Sync manual quota summaries into a management repository .madk/quota/ directory.

Each account gets one read-only summary file. Writers never overwrite a newer
observation with an older one; same-time disagreement is recorded as conflict.
Expiry is evaluated at read time so stale summaries are labelled, not trusted.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path

from .errors import ConflictError
from .registry_sync.projection import quota_view, utc_time

_ACCOUNT = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}")
_FIELDS = {
    "schema_version", "account_id", "state", "remaining_percent", "observed_at",
    "reset_at", "confidence", "hint", "generated_at", "observation_count",
}
_STATES = {"known", "unknown", "conflict", "expired", "unverified"}


def _hint(reading, now):
    if not reading or reading["state"] != "known":
        return {"state": reading["state"] if reading else "unknown", "hint": "verify"}
    reset = reading.get("reset_at")
    if reading["observed_at"] > now:
        state = "conflict"
    elif reset is None:
        state = "unverified"
    elif now >= reset:
        state = "expired"
    else:
        state = "known"
    if state != "known":
        return {"state": state, "hint": "verify"}
    return {"state": state, "hint": "pause" if reading["value"] <= 15 else "none"}


def build_quota_summaries(observations, accounts, *, now=None):
    """Build per-account summary documents from local registry observations."""
    generated = utc_time(now or datetime.now(UTC).isoformat())
    counts = {}
    for row in observations:
        counts[row["account_id"]] = counts.get(row["account_id"], 0) + 1
    summaries = []
    for row in quota_view(observations, set(accounts)):
        if row["unit"] not in (None, "percent"):
            continue
        hint = _hint(row, generated)
        summaries.append({
            "schema_version": "1.0",
            "account_id": row["account_id"],
            "state": hint["state"],
            "remaining_percent": row["value"] if hint["state"] == "known" else None,
            "observed_at": row["observed_at"],
            "reset_at": row.get("reset_at"),
            "confidence": row["confidence"],
            "hint": hint["hint"],
            "generated_at": generated,
            "observation_count": counts.get(row["account_id"], 0),
        })
    return sorted(summaries, key=lambda item: item["account_id"])


def _validate_summary(row):
    if (
        not isinstance(row, dict)
        or set(row) != _FIELDS
        or row["schema_version"] != "1.0"
        or not isinstance(row["account_id"], str)
        or not _ACCOUNT.fullmatch(row["account_id"])
        or row["state"] not in _STATES
        or row["hint"] not in {"pause", "none", "verify"}
        or type(row["observation_count"]) is not int
        or row["observation_count"] < 0
    ):
        raise ValueError("Invalid quota summary")
    value = row["remaining_percent"]
    if value is not None and (type(value) not in (int, float) or not 0 <= value <= 100):
        raise ValueError("Invalid remaining_percent")
    for name in ("observed_at", "reset_at", "generated_at"):
        if row[name] is not None:
            utc_time(row[name])
    return row


def write_quota_summaries(directory, summaries):
    """Write summaries into directory; return (written, unchanged) account lists.

    Refuses to replace a summary whose observed_at is newer than the incoming
    one. Identical content (ignoring generated_at) is an idempotent no-op.
    """
    directory = Path(directory)
    if directory.is_symlink():
        raise ValueError("Quota directory cannot be a symlink")
    directory.mkdir(parents=True, exist_ok=True)
    written, unchanged = [], []
    for summary in summaries:
        _validate_summary(summary)
        target = directory / f"{summary['account_id']}.json"
        if target.is_symlink():
            raise ValueError("Quota summary files cannot be symlinks")
        if target.exists():
            prior = _validate_summary(json.loads(target.read_text(encoding="utf-8")))
            if prior["account_id"] != summary["account_id"]:
                raise ConflictError("Quota summary account mismatch")
            prior_time, new_time = prior["observed_at"], summary["observed_at"]
            if prior_time and (new_time is None or new_time < prior_time):
                raise ConflictError(
                    f"Refusing to overwrite newer quota summary for {summary['account_id']}"
                )
            comparable = {k: v for k, v in summary.items() if k != "generated_at"}
            prior_comparable = {k: v for k, v in prior.items() if k != "generated_at"}
            if comparable == prior_comparable:
                unchanged.append(summary["account_id"])
                continue
        target.write_text(
            json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        written.append(summary["account_id"])
    return written, unchanged


def read_quota_summaries(directory, *, now=None):
    """Read summaries, relabelling expired/conflicting readings at read time."""
    directory = Path(directory)
    if directory.is_symlink():
        raise ValueError("Quota directory cannot be a symlink")
    if not directory.exists():
        return {}
    current = utc_time(now or datetime.now(UTC).isoformat())
    result = {}
    for path in sorted(directory.iterdir()):
        if path.suffix != ".json":
            continue
        if path.is_symlink():
            raise ValueError("Quota summary files cannot be symlinks")
        row = _validate_summary(json.loads(path.read_text(encoding="utf-8")))
        if row["account_id"] in result or path.stem != row["account_id"]:
            raise ConflictError("Duplicate or misplaced quota summary")
        if row["state"] == "known":
            if row["observed_at"] and row["observed_at"] > current:
                row = {**row, "state": "conflict", "hint": "verify", "remaining_percent": None}
            elif row["reset_at"] is None:
                row = {**row, "state": "unverified", "hint": "verify", "remaining_percent": None}
            elif current >= row["reset_at"]:
                row = {**row, "state": "expired", "hint": "verify", "remaining_percent": None}
        result[row["account_id"]] = row
    return result
