"""Sync manual quota summaries into a management repository .madk/quota/ directory.

Each account gets one read-only summary file. Writers never overwrite a newer
observation with an older one; same-time disagreement is recorded as conflict.
Expiry is evaluated at read time so stale summaries are labelled, not trusted.
"""

from __future__ import annotations

import json
import os
import re
import stat
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from .errors import ConflictError
from .quota import VALID_CONFIDENCE, quota_time
from .registry_sync.projection import quota_view

_ACCOUNT = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}")
_FIELDS = {
    "schema_version", "account_id", "state", "remaining_percent", "observed_at",
    "reset_at", "confidence", "hint", "generated_at", "observation_count",
}
_STATES = {"known", "unknown", "conflict", "expired", "unverified"}


def _normalized(row):
    result = dict(row)
    for name in ("observed_at", "reset_at", "received_at", "generated_at"):
        if row.get(name) is not None:
            result[name] = quota_time(row[name])
    # Older automatic Workers wrote "high" for the App Server's reported percentage.
    if result.get("confidence") == "high":
        result["confidence"] = "reported"
    return result


def _at_time(row, now):
    observed, reset = row["observed_at"], row["reset_at"]
    value = row["remaining_percent"]
    state = row["state"]
    if observed and observed > now:
        state = "conflict"
    elif state == "known":
        if not observed or not reset or value is None or row["confidence"] in (None, "unknown"):
            state = "unverified"
        elif now >= reset:
            state = "expired"
        else:
            return {**row, "hint": "pause" if value <= 15 else "none"}
    return {**row, "state": state, "hint": "verify", "remaining_percent": None}


def build_quota_summaries(observations, accounts, *, now=None):
    """Build per-account summary documents from local registry observations."""
    generated = quota_time(now or datetime.now(UTC).isoformat())
    observations = [_normalized(row) for row in observations]
    counts = {}
    for row in observations:
        counts[row["account_id"]] = counts.get(row["account_id"], 0) + 1
    summaries = []
    for row in quota_view(observations, set(accounts)):
        if row["unit"] not in (None, "percent"):
            continue
        summary = {
            "schema_version": "1.0",
            "account_id": row["account_id"],
            "state": row["state"],
            "remaining_percent": row["value"],
            "observed_at": row["observed_at"],
            "reset_at": row.get("reset_at"),
            "confidence": row["confidence"],
            "generated_at": generated,
            "observation_count": counts.get(row["account_id"], 0),
        }
        summaries.append(_at_time(summary, generated))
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
    row = _normalized(row)
    if row["generated_at"] is None or (
        row["confidence"] is not None and row["confidence"] not in VALID_CONFIDENCE
    ):
        raise ValueError("Invalid quota summary")
    return row


def _same_observation(prior, incoming):
    """Never resolve a disagreement by file order, or revive an expired summary."""
    states = {prior["state"], incoming["state"]}
    if "conflict" not in states and all(
        prior[key] == incoming[key] for key in ("reset_at", "confidence")
    ):
        if states == {"known", "expired"}:
            return prior if prior["state"] == "expired" else incoming
        if len(states) == 1 and prior["remaining_percent"] == incoming["remaining_percent"]:
            return incoming
    return {
        **incoming, "state": "conflict", "remaining_percent": None, "reset_at": None,
        "confidence": None, "hint": "verify",
        "generated_at": max(prior["generated_at"], incoming["generated_at"]),
        "observation_count": max(prior["observation_count"], incoming["observation_count"]),
    }


def _publish(target, summary, before_replace):
    """Only expose complete snapshots, including when a probe is interrupted."""
    pending = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".tmp", delete=False) as stream:
            pending = Path(stream.name)
            stream.write((json.dumps(summary, indent=2, sort_keys=True) + "\n").encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        if before_replace is not None:
            before_replace()
        os.replace(pending, target)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)


def write_quota_summaries(directory, summaries, *, before_replace=None):
    """Write summaries into directory; return (written, unchanged) account lists.

    Refuses to replace a summary whose observed_at is newer than the incoming
    one. Identical content (ignoring generated_at) is an idempotent no-op.
    """
    directory = Path(directory)
    if directory.is_symlink():
        raise ValueError("Quota directory cannot be a symlink")
    directory.mkdir(parents=True, exist_ok=True)
    written, unchanged = [], []
    for candidate in summaries:
        summary = _validate_summary(candidate)
        summary = _at_time(summary, summary["generated_at"])
        target = directory / f"{summary['account_id']}.json"
        if target.is_symlink():
            raise ValueError("Quota summary files cannot be symlinks")
        if target.exists():
            prior = _read_summary(target)
            if prior["account_id"] != summary["account_id"]:
                raise ConflictError("Quota summary account mismatch")
            prior_time, new_time = prior["observed_at"], summary["observed_at"]
            if prior_time and (new_time is None or new_time < prior_time):
                raise ConflictError(
                    f"Refusing to overwrite newer quota summary for {summary['account_id']}"
                )
            if prior_time and new_time == prior_time:
                summary = _same_observation(prior, summary)
            comparable = {k: v for k, v in summary.items() if k != "generated_at"}
            prior_comparable = {k: v for k, v in prior.items() if k != "generated_at"}
            if comparable == prior_comparable:
                unchanged.append(summary["account_id"])
                continue
        _publish(target, summary, before_replace)
        written.append(summary["account_id"])
    return written, unchanged


def read_quota_summaries(directory, *, now=None, account_id=None):
    """Read summaries, relabelling expired/conflicting readings at read time."""
    directory = Path(directory)
    if directory.is_symlink():
        raise ValueError("Quota directory cannot be a symlink")
    if not directory.exists():
        return {}
    current = quota_time(now or datetime.now(UTC).isoformat())
    result = {}
    if account_id is not None and not _ACCOUNT.fullmatch(account_id):
        raise ValueError("Invalid quota account")
    paths = sorted(directory.iterdir()) if account_id is None else [directory / f"{account_id}.json"]
    for path in paths:
        if path.suffix != ".json":
            continue
        if path.is_symlink():
            raise ValueError("Quota summary files cannot be symlinks")
        row = _read_summary(path)
        if row["account_id"] in result or path.stem != row["account_id"]:
            raise ConflictError("Duplicate or misplaced quota summary")
        result[row["account_id"]] = _at_time(row, current)
    return result


def _member_source(directory):
    # Use the target checkout's own registry, never a separately supplied allowlist.
    root = directory.parent
    candidates = [root / f"agents.{ext}" for ext in ("json", "yaml", "yml")]
    for path in (root, directory, *candidates):
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        attributes = getattr(info, "st_file_attributes", 0)
        if stat.S_ISLNK(info.st_mode) or attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("Linked project quota path")
    files = [path for path in candidates if path.exists()]
    if len(files) != 1 or not files[0].is_file():
        raise ValueError("Expected one project registry")
    return files[0].suffix, files[0].read_bytes()


def _project_accounts(suffix, raw):
    from .identity import validate_agents_registry

    text = raw.decode("utf-8")
    if suffix == ".json":
        roster = parse_registry_json(text)
    else:
        try:
            import yaml
        except ImportError:
            raise ValueError("YAML support unavailable") from None

        class UniqueLoader(yaml.SafeLoader):
            def construct_mapping(self, node, deep=False):
                mapping = super().construct_mapping(node, deep=deep)
                if len(mapping) != len(node.value):
                    raise ValueError("Duplicate member field")
                return mapping

        try:
            roster = yaml.load(text, Loader=UniqueLoader)
        except yaml.YAMLError:
            raise ValueError("Invalid project registry") from None
    if validate_agents_registry(roster):
        raise ValueError("Invalid project registry")
    return {a["account_id"] for a in roster["agents"] if a["status"] == "enabled"}


def export_project_quota(registry, directory):
    """Manual single-writer export to a trusted local management checkout."""
    directory = Path(directory)
    source = _member_source(directory)
    members = _project_accounts(*source)
    accounts = registry.read("account")
    allowed = {key for key in members if key in accounts and accounts[key]["status"] == "active"}
    if any(not _ACCOUNT.fullmatch(key) for key in allowed) or len(
        {key.casefold() for key in allowed}
    ) != len(allowed):
        raise ValueError("Ambiguous quota filenames")

    def check_membership():
        if _member_source(directory) != source:
            raise ValueError("Project registry changed")

    # A previous export can outlive membership. Never remove an operator's files.
    if directory.exists():
        expected = {key + ".json" for key in allowed}
        for path in directory.iterdir():
            # A killed writer can leave a complete summary under a temporary name.
            if path.name.lower().endswith(".tmp") or (
                path.suffix.lower() == ".json" and path.name not in expected
            ):
                raise ValueError("Review old quota files")
        read_quota_summaries(directory)

    # Shared accounts use the latest observation across projects, even when
    # the project that reported it is not the one receiving the summary.
    summaries = build_quota_summaries(registry.read("quota").values(), allowed)
    check_membership()
    result = write_quota_summaries(directory, summaries, before_replace=check_membership)
    check_membership()
    return result


def parse_registry_json(text):
    """Reject ambiguous fields before validating membership or quota evidence."""
    return json.loads(text, object_pairs_hook=_unique_fields)


def _unique_fields(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Duplicate registry field")
    return data


def _read_summary(path):
    return _validate_summary(parse_registry_json(path.read_text(encoding="utf-8")))
