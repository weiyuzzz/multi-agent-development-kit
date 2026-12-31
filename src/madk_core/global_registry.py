"""Local, append-only registration in a private .madk-global directory."""

import argparse
import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass, fields
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from .enums import AccountStatus
from .errors import ConflictError
from .models import Account, QuotaObservation
from .quota_sync import parse_registry_json
from .registry_sync.projection import nonempty, quota_observation, quota_view, utc_time


@dataclass(frozen=True, slots=True)
class Device:
    device_id: str
    account_id: str
    display_name: str


# Directory, identity field, required text fields, other allowed fields.
_RECORDS = {
    "account": (
        "accounts",
        "account_id",
        {f.name for f in fields(Account)},
        {"created_at", "updated_at"},
    ),
    "device": ("devices", "device_id", {f.name for f in fields(Device)}, set()),
    "quota": (
        "quota-observations",
        "observation_id",
        {f.name for f in fields(QuotaObservation)} - {"remaining_percent"},
        {"remaining_percent", "value", "unit", "reset_at"},
    ),
}


def _validate(kind, row):
    _, key, required, optional = _RECORDS[kind]
    if (
        not isinstance(row, dict)
        or row.get("schema_version") != "1.0"
        or row.keys() - required - optional - {"schema_version"}
        or not all(nonempty(row.get(name)) for name in required)
    ):
        raise ValueError(f"Invalid {kind} fields or version")
    for name in {"created_at", "updated_at", "observed_at", "received_at", "reset_at"} & row.keys():
        if not nonempty(row[name]) or not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:[.]\d{1,6})?(?:Z|[+-]\d{2}:[0-5]\d)",
            row[name],
        ):
            raise ValueError("Expected a timestamp with timezone and at most microsecond precision")
    if kind == "account":
        if row["status"] not in set(AccountStatus):
            raise ValueError("Invalid account status")
        for name in optional & row.keys():
            utc_time(row[name])
    elif kind == "quota":
        pair = {"value", "unit"} & row.keys()
        if pair and (len(pair) != 2 or "remaining_percent" in row):
            raise ValueError("Use either remaining_percent or value and unit")
        # Use the same validation and UTC representation as the offline sync projection.
        row = {
            "schema_version": "1.0",
            **quota_observation(
                {
                    "project_id": row["project_id"],
                    "aggregate_type": "account",
                    "aggregate_id": row["account_id"],
                    "payload": row,
                },
                row["received_at"],
            ),
        }
    return row[key], row


class GlobalRegistry:
    """A trusted local admin workspace. No project authority or remote writes."""

    def __init__(self, root: Path):
        self.root = Path(root)

    def _directory(self, kind):
        directory = self.root / _RECORDS[kind][0]
        if directory.is_symlink():
            raise ValueError("Registry directories cannot be symlinks")
        return directory

    def read(self, kind):
        """Read by embedded identity, including existing noncanonical filenames."""
        records = {}
        identities = set()
        directory = self._directory(kind)
        if not directory.exists():
            return records
        for path in sorted(directory.iterdir()):
            if path.suffix != ".json":
                continue
            if path.is_symlink():
                raise ValueError("Registry files cannot be symlinks")
            record = parse_registry_json(path.read_text(encoding="utf-8"))
            key, row = _validate(kind, record)
            if key in records:
                raise ConflictError("Duplicate registration ID")
            if kind == "account":
                identity = (row["platform"], row["platform_account_id"])
                if identity in identities:
                    raise ConflictError("Duplicate platform account")
                identities.add(identity)
            records[key] = row
        if kind != "account":
            accounts = self.read("account")
            if any(row["account_id"] not in accounts for row in records.values()):
                raise ValueError("Unknown account")
        return records

    def register(self, kind, record):
        """Return True for a new record and False for an identical retry."""
        key, row = _validate(kind, record)
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        lock = self.root / ".register.lock"
        try:
            lock.mkdir()
        except FileExistsError:
            raise ConflictError("Registry writer lock already exists") from None
        try:
            accounts = self.read("account")
            if kind != "account" and row["account_id"] not in accounts:
                raise ValueError("Unknown account")
            existing = accounts if kind == "account" else self.read(kind)
            if key in existing:
                prior = existing[key]
                if kind == "quota":
                    # Preserve first receipt when replaying an offline report.
                    row["received_at"] = prior["received_at"]
                if prior != row:
                    raise ConflictError("Registration ID already has different data")
                return False
            if kind == "account" and any(
                a["platform"] == row["platform"]
                and a["platform_account_id"] == row["platform_account_id"]
                for a in accounts.values()
            ):
                raise ConflictError("Platform account already registered")
            directory = self._directory(kind)
            directory.mkdir(exist_ok=True, mode=0o700)
            target = directory / (hashlib.sha256(key.encode()).hexdigest() + ".json")
            with tempfile.TemporaryDirectory(dir=directory) as staging:
                temp = Path(staging) / "record"
                with open(
                    temp,
                    "w",
                    encoding="utf-8",
                    opener=lambda path, flags: os.open(path, flags, 0o600),
                ) as stream:
                    json.dump(row, stream, allow_nan=False, indent=2, sort_keys=True)
                    stream.write("\n")
                os.link(temp, target)
            return True
        finally:
            lock.rmdir()

    def record_quota(
        self, *, account_id, remaining, reset_at, source, project_id, session_id, observed_at=None
    ):
        """Append one manual percentage reading. Never change account or lease state."""
        if remaining is None:
            raise ValueError("Manual readings require a remaining percentage")
        now = utc_time(datetime.now(UTC).isoformat())
        observation_id = uuid4().hex
        self.register(
            "quota",
            {
                "schema_version": "1.0",
                "observation_id": observation_id,
                "account_id": account_id,
                "project_id": project_id,
                "session_id": session_id,
                "observed_at": now if observed_at is None else observed_at,
                "received_at": now,
                "reset_at": reset_at,
                "value": remaining,
                "unit": "percent",
                "source": source,
                "confidence": "reported",
            },
        )
        return observation_id

    def latest(self, account_id):
        if account_id not in self.read("account"):
            raise ValueError("Unknown account")
        return quota_view(self.read("quota").values(), {account_id})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Private .madk-global directory")
    commands = parser.add_subparsers(dest="action", required=True)
    put = commands.add_parser("register")
    put.add_argument("kind", choices=_RECORDS)
    put.add_argument("file", type=Path)
    commands.add_parser("list").add_argument("kind", choices=_RECORDS)
    commands.add_parser("latest").add_argument("account_id")
    record = commands.add_parser("record-quota", help="Append a manual quota observation")
    for name in ("account-id", "project-id", "session-id", "source"):
        record.add_argument("--" + name, required=True)
    record.add_argument("--remaining", required=True, type=float, help="Percent remaining (0–100)")
    record.add_argument("--reset-at", required=True, help="Next reset with UTC offset")
    record.add_argument("--observed-at", help="Reading time with UTC offset (default: now)")
    local = commands.add_parser(
        "estimate-usage", help="Preview cumulative local Codex tokens for one session"
    )
    local.add_argument("--rollout", required=True, type=Path, help="Dated Codex rollout JSONL")
    for name in ("account-id", "project-id", "session-id"):
        local.add_argument("--" + name, required=True)
    local.add_argument("--record", action="store_true", help="Append to the private registry")
    export = commands.add_parser(
        "export-quota", help="Export active accounts using the adjacent agents registry"
    )
    export.add_argument("directory", type=Path, help="Target .madk/quota directory")
    args = parser.parse_args(argv)
    registry = GlobalRegistry(args.root)
    try:
        if args.action == "register":
            record = parse_registry_json(args.file.read_text(encoding="utf-8"))
            result = {"created": registry.register(args.kind, record)}
        elif args.action == "estimate-usage":
            from .local_usage import estimate

            result = estimate(registry, args)
        elif args.action == "record-quota":
            result = {
                "observation_id": registry.record_quota(
                    account_id=args.account_id,
                    project_id=args.project_id,
                    session_id=args.session_id,
                    remaining=args.remaining,
                    reset_at=args.reset_at,
                    source=args.source,
                    observed_at=args.observed_at,
                )
            }
        elif args.action == "export-quota":
            from .quota_sync import export_project_quota

            written, unchanged = export_project_quota(registry, args.directory)
            result = {"written": written, "unchanged": unchanged}
        elif args.action == "list":
            result = list(registry.read(args.kind).values())
        else:
            result = registry.latest(args.account_id)
    except (OSError, ValueError, TypeError, OverflowError, RecursionError, ConflictError):
        if args.action == "export-quota":
            parser.error(
                "Export stopped. Check the adjacent agents.json, agents.yml or agents.yaml "
                "(YAML requires the yaml extra), account records and existing quota files. "
                "Review leftover .tmp files and staged changes before retrying or sharing."
            )
        parser.error(
            "Registry operation failed. Check fields, account references, IDs and writer lock."
        )
    print(json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    main()
