"""Estimate cumulative Codex usage from one explicitly selected local rollout."""

import hashlib
import json
import os
import re
import stat
from datetime import UTC, datetime
from pathlib import Path

from .registry_sync.projection import utc_time

_ROLLOUT = re.compile(
    r"rollout-\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}-"
    r"([0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})\.jsonl"
)


def _session_file(path):
    """Only open regular, unlinked session files under the trusted Codex home."""
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    root = home.absolute() / "sessions"
    relative = path.absolute().relative_to(root)
    match = _ROLLOUT.fullmatch(relative.name)
    if not match or not re.fullmatch(r"\d{4}/\d{2}/\d{2}", relative.parent.as_posix()):
        raise ValueError("Expected a dated Codex rollout")
    current = root.parent
    for part in ("sessions", *relative.parts):
        current /= part
        info = current.lstat()
        if stat.S_ISLNK(info.st_mode) or (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise ValueError("Linked session paths are not supported")
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("Expected one regular session file")
    return match[1], root


def _snapshot(path, session):
    # Bound each read and stop at the initial file size even during a live turn.
    limit = 1024 * 1024
    observed = total = previous_time = None
    samples = skipped = 0
    identified = False
    with path.open("rb") as stream:
        remaining = os.fstat(stream.fileno()).st_size
        while remaining:
            line = stream.readline(min(limit, remaining))
            if not line:
                raise ValueError("Session truncated during read")
            remaining -= len(line)
            if not line.endswith(b"\n") and remaining:
                while remaining and not line.endswith(b"\n"):
                    line = stream.readline(min(limit, remaining))
                    if not line:
                        raise ValueError("Session truncated during read")
                    remaining -= len(line)
                skipped += 1
                continue
            if b'"token_count"' not in line and b'"session_meta"' not in line:
                continue
            try:
                row = json.loads(line)
            except (ValueError, RecursionError):
                skipped += 1
                continue
            if not isinstance(row, dict) or not isinstance(row.get("payload"), dict):
                continue
            payload = row["payload"]
            if row.get("type") == "session_meta":
                if payload.get("id") != session:
                    raise ValueError("Mismatched session")
                identified = True
                continue
            if row.get("type") != "event_msg" or payload.get("type") != "token_count":
                continue
            try:
                value = payload["info"]["total_token_usage"]["total_tokens"]
                timestamp = utc_time(row["timestamp"])
                if type(value) is not int or not 0 <= value < 2**63:
                    raise ValueError
            except (KeyError, ValueError, TypeError, OverflowError):
                skipped += 1
                continue
            if total is not None and (value < total or timestamp < previous_time):
                raise ValueError("Ambiguous cumulative usage")
            previous_time = timestamp
            samples += 1
            if value != total:
                observed, total = timestamp, value
    if not identified or total is None:
        raise ValueError("No identified cumulative token usage")
    return observed, total, samples, skipped


def estimate(registry, args):
    session, sessions = _session_file(args.rollout)
    if args.record and registry.root.resolve().is_relative_to(sessions.resolve()):
        raise ValueError("Keep registry writes outside the session tree")
    observed, total, samples, skipped = _snapshot(args.rollout, session)
    # Bind a snapshot to its source, so relabelling it cannot silently duplicate it.
    key = hashlib.sha256(f"codex:{session}:{observed}".encode()).hexdigest()
    row = {
        "schema_version": "1.0",
        "observation_id": key,
        "account_id": args.account_id,
        "project_id": args.project_id,
        "session_id": args.session_id,
        "observed_at": observed,
        "received_at": utc_time(datetime.now(UTC).isoformat()),
        "value": total,
        "unit": "tokens",
        "confidence": "estimated",
        "source": "local-estimate",
    }
    created = False
    if args.record:
        account = registry.read("account").get(args.account_id)
        if not account or account["platform"] != "codex":
            raise ValueError("Expected a registered Codex account")
        created = registry.register("quota", row)
        if not created:
            row = registry.read("quota")[key]
    return {
        "observation": row,
        "samples": samples,
        "skipped": skipped,
        "record_requested": args.record,
        "created": created,
        "uncertainty": (
            "Local cumulative session counter only. Incomplete logs, forks or account "
            "switches can distort attribution. Not billed usage or remaining quota."
        ),
    }
