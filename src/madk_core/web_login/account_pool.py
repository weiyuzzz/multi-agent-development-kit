"""Manual account inventory. Never creates device credentials or execution authority."""

import re
from datetime import UTC, datetime
from uuid import uuid4

from ..errors import ConflictError
from ..event_store import JsonlEventStore
from .access import identifier
from .usage import freshness

COMMON = {"action", "account_id", "version", "accounts_version"}
FIELDS = {"bind": {"location", "device"}, "unbind": set(), "quota": {"five_hour", "weekly"}}


def validate(command):
    if not isinstance(command, dict):
        raise TypeError
    action = command.get("action")
    if (
        not isinstance(action, str)
        or action not in FIELDS
        or set(command)
        != COMMON
        | FIELDS[action]
        | ({"identity"} if action == "bind" and "identity" in command else set())
        or not identifier(command["account_id"])
        or any(
            type(command[k]) is not int or command[k] < 0 for k in ("version", "accounts_version")
        )
    ):
        raise ValueError
    if action == "bind" and (
        command["location"] not in ("local", "cloud") or not identifier(command["device"])
    ):
        raise ValueError
    if "identity" in command and (
        not isinstance(command["identity"], str)
        or not re.fullmatch("[0-9a-f]{24}", command["identity"])
    ):
        raise ValueError
    if action == "quota":
        for field in FIELDS[action]:
            value = command[field]
            if value is not None and (type(value) is not int or not 0 <= value <= 100):
                raise ValueError


def update(profiles, command, stamp):
    row = profiles.setdefault(command["account_id"], {})
    action = command["action"]
    values = {k: command[k] for k in FIELDS[action]}
    if action == "quota":
        row["quota"] = {**values, "time": stamp}
    elif action == "unbind":
        if "binding" not in row:
            raise ConflictError("Not bound")
        del row["binding"]
    else:
        if "identity" in command:
            values["identity"] = command["identity"]
            if any(
                k != command["account_id"]
                and p.get("binding", {}).get("identity") == values["identity"]
                for k, p in profiles.items()
            ):
                raise ConflictError("Login already bound")
        if row.get("binding") == values:
            raise ConflictError("Already bound")
        if any(
            p.get("binding", {}).get("device") == values["device"]
            and p["binding"]["location"] != values["location"]
            for k, p in profiles.items()
            if k != command["account_id"]
        ):
            raise ConflictError("Device location mismatch")
        row["binding"] = values


class AccountPool:
    def __init__(self, directory):
        self.directory = directory
        self.store = JsonlEventStore(directory / "account-pool.jsonl")

    def load(self):
        if self.store.path.is_symlink() or self.store.lock_path.is_symlink():
            raise ValueError
        profiles, audit = {}, []
        for n, event in enumerate(self.store.read_all()):
            c = event["payload"]["command"]
            validate(c)
            if (
                event["schema_version"] != "1.0"
                or event["project_id"] != "_global"
                or event["aggregate_type"] != "account_pool"
                or event["aggregate_id"] != c["account_id"]
                or event["event_type"] != "pool." + c["action"]
                or not identifier(event["actor_id"])
                or c["version"] != n
                or event["expected_revision"] != n
            ):
                raise ValueError
            stamp = event["recorded_at"]
            if datetime.fromisoformat(stamp).tzinfo is None:
                raise ValueError
            update(profiles, c, stamp)
            audit.append(
                {
                    **c,
                    "id": event["event_id"],
                    "version": n + 1,
                    "time": stamp,
                    "actor": event["actor_id"],
                }
            )
        return profiles, audit

    def read(self, registry):
        profiles, audit = self.load()
        now = datetime.now(UTC)
        for p in profiles.values():
            if q := p.get("quota"):
                q["freshness"] = freshness(q["time"], now)
        projects, _ = registry.load()
        for project in projects.values():
            for agent, account in project["members"].items():
                profiles.setdefault(account, {}).setdefault("roles", []).append(
                    {
                        "project": project["id"],
                        "agent": agent,
                        "role": "Leader" if agent == project["leader"] else "Worker",
                    }
                )
        return {"version": len(audit), "profiles": profiles, "audit": audit[-20:][::-1]}

    def change(self, command, actor, accounts):
        validate(command)
        profiles, audit = self.load()
        key = command["account_id"]
        statuses = {a["account_id"]: a["status"] for a in accounts["accounts"]}
        if (
            command["version"] != len(audit)
            or command["accounts_version"] != accounts["version"]
            or statuses.get(key) in (None, "removed")
            or (command["action"] == "bind" and statuses[key] != "active")
        ):
            raise ConflictError("Account state changed")
        if "identity" in command:
            from .local_status import sources

            observed = sources(self.directory, datetime.now(UTC).timestamp())
            if observed.get(command["device"], {}).get("identity") != command["identity"] or (
                command["device"] == "local" and command["location"] != "local"
            ):
                raise ConflictError("Refresh the device observation")
        stamp = datetime.now(UTC).isoformat()
        update(profiles, command, stamp)
        event = uuid4().hex
        version = self.store.append(
            {
                "schema_version": "1.0",
                "project_id": "_global",
                "event_id": event,
                "idempotency_key": event,
                "aggregate_type": "account_pool",
                "aggregate_id": key,
                "actor_id": actor,
                "event_type": "pool." + command["action"],
                "recorded_at": stamp,
                "occurred_at": stamp,
                "expected_revision": len(audit),
                "payload": {"command": command},
            },
            expected_revision=len(audit),
        )
        return {"version": version, "event": event}
