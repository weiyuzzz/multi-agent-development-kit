"""Opt-in local pilot. A journal entry is both the change and its audit evidence."""

import json
import time
from dataclasses import asdict

from flask import abort, jsonify, request

from ..engine import ProtocolEngine
from ..errors import ConflictError, MadkError
from ..event_store import JsonlEventStore
from ..models import Account
from .access import identifier, unique_keys
from .account_pool import AccountPool
from .account_pool import validate as validate_pool

FIELDS = {"account_id", "username", "platform", "platform_account_id"}
ACTIONS = {
    "suspend": ProtocolEngine.request_account_suspension,
    "finalize": ProtocolEngine.finalize_account_suspension,
    "restore": ProtocolEngine.restore_account,
    "retire": ProtocolEngine.remove_account,
}


class ReconciliationPending(Exception):
    pass


def validate(command):
    if not isinstance(command, dict):
        raise TypeError
    action = command.get("action")
    fields = FIELDS if action == "register" else {"account_id"}
    if (
        not isinstance(action, str)
        or action not in (*ACTIONS, "register")
        or set(command) != fields | {"action", "version"}
        or not identifier(command["account_id"])
        or type(command["version"]) is not int
        or command["version"] < 0
    ):
        raise ValueError
    if action == "register":
        if not identifier(command["platform"]):
            raise ValueError
        for field in ("username", "platform_account_id"):
            text = command[field]
            if (
                not isinstance(text, str)
                or not 1 <= len(text) <= 80
                or text.strip() != text
                or not text.isprintable()
            ):
                raise ValueError


def transition(engine, command, actor):
    validate(command)
    action = command["action"]
    key = command["account_id"]
    if action == "register":
        account = Account(**{name: command[name] for name in FIELDS})
        if any(
            a.platform.casefold() == account.platform.casefold()
            and a.platform_account_id == account.platform_account_id
            for a in engine.accounts.values()
        ):
            raise ConflictError("Duplicate platform identity")
        engine.add_account(account, actor_id=actor)
    else:
        if (
            action == "suspend"
            and key in engine.accounts
            and engine.accounts[key].status != "active"
        ):
            raise ConflictError("Already paused")
        ACTIONS[action](engine, key, actor_id=actor)
    return engine.events[-1]


class AccountJournal:
    def __init__(self, directory):
        self.directory = directory
        self.store = JsonlEventStore(directory / "accounts.jsonl")
        self.clearance = directory / "clearance.json"

    def _load(self):
        engine = ProtocolEngine()
        audit = []
        for index, row in enumerate(self.store.read_all()):
            command = row["payload"]["command"]
            if (
                row["schema_version"] != "1.0"
                or row["aggregate_type"] != "account"
                or command["version"] != index
                or row["expected_revision"] != index
                or row["project_id"] != "_global"
                or not identifier(row["actor_id"])
            ):
                raise ValueError
            event = transition(engine, command, row["actor_id"])
            if row["event_type"] != event.event_type or row["aggregate_id"] != event.aggregate_id:
                raise ValueError
            audit.append(
                {
                    "version": index + 1,
                    "id": row["event_id"],
                    "actor": row["actor_id"],
                    "account_id": event.aggregate_id,
                    "action": command["action"],
                    "time": row["recorded_at"],
                }
            )
        return engine, audit

    def _clear(self, command, audit):
        # A browser cannot attest to remote leases or memberships. Require
        # an independent operator's private, short-lived, revision-bound readback.
        try:
            report = json.loads(self.clearance.read_bytes(), object_pairs_hook=unique_keys)
            return (
                isinstance(report, dict)
                and bool(audit)
                and report.get("event") == audit[-1]["id"]
                and report.get("account_id") == command["account_id"]
                and report.get("all_projects_checked") is True
                and report.get("open_leases") == []
                and (command["action"] != "retire" or report.get("memberships") == [])
                and type(report.get("observed_at")) is int
                and 0 <= time.time() - report["observed_at"] <= 300
            )
        except (OSError, ValueError, RecursionError):
            return False

    def read(self):
        engine, audit = self._load()
        return {
            "version": len(audit),
            "accounts": [asdict(row) for row in engine.accounts.values()],
            "audit": audit[-20:][::-1],
            "mode": "isolated",
        }

    def change(self, command, actor):
        validate(command)
        engine, audit = self._load()
        if len(audit) != command["version"]:
            raise ConflictError("Stale version")
        if command["action"] in ("finalize", "retire") and not self._clear(command, audit):
            raise ReconciliationPending
        event = asdict(transition(engine, command, actor))
        event["expected_revision"] = len(audit)
        event["payload"] = {"command": command}
        version = self.store.append(event, expected_revision=len(audit))
        return {"version": version, "event": event["event_id"]}


def install_accounts(app, authorize, journal, registry):
    pool = AccountPool(journal.directory)

    @app.post("/api/accounts/pool")
    @app.route("/api/accounts", methods=["GET", "POST"])
    def accounts_api():
        with authorize(admin=True) as grant:
            try:
                if request.method != "POST":
                    return jsonify(**journal.read(), pool=pool.read(registry))
                is_pool = request.path == "/api/accounts/pool"
                try:
                    command = json.loads(request.get_data(), object_pairs_hook=unique_keys)
                    (validate_pool if is_pool else validate)(command)
                except (ValueError, TypeError, RecursionError):
                    abort(400)
                try:
                    if is_pool:
                        return jsonify(pool.change(command, grant.actor, journal.read()))
                    if command["action"] == "retire":
                        if pool.load()[0].get(command["account_id"], {}).get("binding"):
                            raise ReconciliationPending
                        projects, _ = registry.load()
                        if any(
                            command["account_id"] in p["members"].values()
                            for p in projects.values()
                        ):
                            raise ReconciliationPending
                    return jsonify(journal.change(command, grant.actor))
                except ReconciliationPending:
                    return jsonify(error="reconciliation"), 409
                except MadkError:
                    return jsonify(error="conflict"), 409
            except (OSError, KeyError, TypeError, ValueError, MadkError, RecursionError):
                return jsonify(error="unavailable"), 503
