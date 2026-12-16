"""Isolated global project catalogue, separate from the private login policy."""

import json
import re
from datetime import UTC, datetime
from uuid import uuid4

from flask import abort, jsonify, request

from ..errors import ConflictError, MadkError
from ..event_store import JsonlEventStore
from .access import identifier, unique_keys

REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}")
FIELDS = {"create": {"name", "repos"}, "configure": {"name", "repos"}}


def validate(c):
    if not isinstance(c, dict) or c.get("action") not in FIELDS:
        raise ValueError
    if (
        set(c) != FIELDS[c["action"]] | {"version", "action", "project"}
        or type(c["version"]) is not int
        or c["version"] < 0
        or not identifier(c["project"])
    ):
        raise ValueError
    name, repos = c["name"], c["repos"]
    if (
        not isinstance(name, str)
        or not 1 <= len(name) <= 80
        or not name.isprintable()
        or name != name.strip()
        or not isinstance(repos, list)
        or not 1 <= len(repos) <= 4
        or not all(isinstance(r, str) and REPO.fullmatch(r) for r in repos)
        or len({r.lower() for r in repos}) != len(repos)
    ):
        raise ValueError


def transition(before, c):
    if (before is None) != (c["action"] == "create"):
        raise ConflictError
    return {
        **(before or {}),
        "id": c["project"],
        "name": c["name"],
        "repos": [r.lower() for r in c["repos"]],
    }


class Registry:
    def __init__(self, directory):
        self.store = JsonlEventStore(directory / "projects.jsonl")

    def load(self):
        projects, audit = {}, []
        for i, row in enumerate(self.store.read_all()):
            c = row["payload"]["command"]
            validate(c)
            key = c["project"]
            if (
                row["expected_revision"] != i
                or c["version"] != i
                or row["schema_version"] != "1.0"
                or row["aggregate_type"] != "project"
                or row["aggregate_id"] != key
                or row["project_id"] != key
                or not identifier(row["actor_id"])
                or row["event_type"] != "project." + c["action"]
            ):
                raise ValueError
            before = projects.get(key)
            after = projects[key] = transition(before, c)
            audit.append(
                {
                    "id": row["event_id"],
                    "version": i + 1,
                    "project": key,
                    "actor": row["actor_id"],
                    "time": row["recorded_at"],
                    "action": c["action"],
                    "before": before,
                    "after": after,
                }
            )
        return projects, audit

    def change(self, c, actor):
        validate(c)
        projects, audit = self.load()
        if c["version"] != len(audit):
            raise ConflictError
        key = c["project"]
        transition(projects.get(key), c)
        now = datetime.now(UTC).isoformat()
        event = uuid4().hex
        version = self.store.append(
            {
                "event_id": event,
                "schema_version": "1.0",
                "event_type": "project." + c["action"],
                "project_id": key,
                "aggregate_type": "project",
                "aggregate_id": key,
                "actor_id": actor,
                "idempotency_key": event,
                "recorded_at": now,
                "occurred_at": now,
                "expected_revision": len(audit),
                "payload": {"command": c},
            },
            expected_revision=len(audit),
        )
        return {"event": event, "version": version}


def install_registry(app, authorize, registry):
    @app.route("/api/registry", methods=["GET", "POST"])
    @app.get("/api/registry/<project>/issues/<owner>/<repo>/<int:number>")
    def catalogue(project=None, owner=None, repo=None, number=None):
        with authorize(admin=True) as grant:
            try:
                if request.method == "POST":
                    try:
                        c = json.loads(request.get_data(), object_pairs_hook=unique_keys)
                        validate(c)
                    except (ValueError, TypeError, RecursionError):
                        abort(400)
                    try:
                        return jsonify(registry.change(c, grant.actor))
                    except ConflictError:
                        return jsonify(error="conflict"), 409
                projects, audit = registry.load()
                if project is not None:
                    slug = f"{owner}/{repo}".lower()
                    if (
                        number < 1
                        or project not in projects
                        or slug not in projects[project]["repos"]
                    ):
                        abort(404)
                    return jsonify(project=project, issue_ref=f"{slug}#{number}")
                return jsonify(
                    mode="isolated",
                    projects=list(projects.values()),
                    version=len(audit),
                    audit=audit[-20:][::-1],
                )
            except (MadkError, OSError, ValueError, KeyError, TypeError, RecursionError):
                return jsonify(error="unavailable"), 503
