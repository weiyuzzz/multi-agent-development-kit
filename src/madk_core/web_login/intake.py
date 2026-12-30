"""Offline Issue import and first-dispatch rehearsal. No execution adapter."""

import hashlib
import json
from datetime import UTC, datetime
from uuid import uuid4

from flask import abort, jsonify, request

from ..errors import ConflictError, MadkError
from ..event_store import JsonlEventStore
from ..issue_ref import validate_issue_ref
from .access import unique_keys
from .intake_planning import display_issues

PRIORITIES = ("P0", "P1", "P2", "P3")


def text(value, limit):
    return (
        isinstance(value, str)
        and 0 < len(value) <= limit
        and value.isprintable()
        and value == value.strip()
    )


def normalize(rows, repos):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 500:
        raise ValueError
    issues = {}
    for row in rows:
        if not isinstance(row, dict) or set(row) != {
            "ref",
            "title",
            "labels",
            "points",
            "priority",
        }:
            raise ValueError
        ref = validate_issue_ref(row["ref"]).lower()
        labels = row["labels"]
        points = row["points"]
        if (
            ref.split("#")[0] not in repos
            or ref in issues
            or not text(row["title"], 200)
            or not isinstance(labels, list)
            or len(labels) > 30
            or not all(text(x, 64) for x in labels)
            or (
                points is not None
                and (type(points) is not int or points not in (1, 2, 3, 5, 8, 13, 21, 34, 55, 89))
            )
            or row["priority"] not in (*PRIORITIES, None)
        ):
            raise ValueError
        explicit = {
            x.split(":")[1].upper()
            for x in labels
            if x.lower() in {f"priority:{p.lower()}" for p in PRIORITIES}
        }
        if row["priority"]:
            explicit.add(row["priority"])
        if len(explicit) > 1:
            raise ValueError
        priority = next(iter(explicit), None)
        suggestion = "P1" if "type:bug" in labels else "P2"
        issues[ref] = {
            **row,
            "ref": ref,
            "priority": priority,
            "suggestion": None if priority else suggestion,
        }
    return sorted(issues.values(), key=lambda i: (i["priority"] or "Z", i["ref"]))


def unpack(value, repos):
    if isinstance(value, list):
        return value, normalize(value, repos), None
    from .github_public import APP_VERSION, VERSION

    extra = {}
    if isinstance(value, dict) and value.get("schema_version") == APP_VERSION:
        extra = {k: value.get(k) for k in ("repository_id", "installation_id")}
        if any(type(i) is not int or i <= 0 for i in extra.values()):
            raise ValueError

    if (
        not isinstance(value, dict)
        or set(value) != {"schema_version", "repo", "observed", "issues", "pulls", *extra}
        or value["schema_version"] not in (VERSION, APP_VERSION)
        or [value["repo"]] != repos
        or type(value["observed"]) is not int
        or not 0 < value["observed"] <= 253402300799
    ):
        raise ValueError
    issues = normalize(value["issues"], repos) if value["issues"] != [] else []
    pulls = normalize(value["pulls"], repos) if value["pulls"] != [] else []
    for pull in pulls:
        del pull["suggestion"]
    if {i["ref"] for i in issues} & {p["ref"] for p in pulls}:
        raise ValueError
    return (
        value["issues"],
        issues,
        {
            "schema_version": value["schema_version"],
            **extra,
            "repo": value["repo"],
            "observed": value["observed"],
            "pulls": pulls,
        },
    )


def preview(source, p, history):
    if source.is_symlink() or source.stat().st_size > 4000000:
        raise ValueError
    project = p["id"]
    rows = json.loads(source.read_bytes(), object_pairs_hook=unique_keys)[project]
    rows, issues, github = unpack(rows, p["repos"])
    revision = next(e["version"] for e in reversed(history) if e["project"] == project)
    content = [project, revision, issues]
    if github:
        content.extend([github["repo"], github["pulls"]])
        if "installation_id" in github:
            content.extend([github["installation_id"], github["repository_id"]])
    digest = hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()
    return rows, issues, revision, digest, github


def read_events(ledger):
    if ledger.path.is_symlink():
        raise ValueError
    return ledger.read_all()


def current(events, project, digest):
    latest = []
    for e in events:
        if e["project_id"] != project:
            continue
        if e["payload"]["action"] == "import":
            latest = []
        if e["payload"]["digest"] == digest:
            latest.append(e)
    return latest


def task_view(source, project, history, events, active):
    key = project["id"]
    result = {
        "id": key,
        "name": project["name"],
        "leader": project["leader"],
        "available": project["members"].get(project["leader"]) in active,
        "issues": [],
        "confirmed": None,
        "state": "empty",
    }
    if not any(e["project_id"] == key for e in events):
        return result
    try:
        _, issues, _, digest, github = preview(source, project, history)
    except (OSError, ValueError, KeyError, TypeError, RecursionError, MadkError):
        return {**result, "state": "unavailable"}
    matches = current(events, key, digest)
    if not matches:
        return {**result, "state": "stale"}
    result["github"] = github
    # A pause changes availability, not the receipt for this import.
    confirmed = matches[-1]["payload"]["ref"]
    return {**result, "state": "imported", "issues": display_issues(issues), "confirmed": confirmed}


def install_intake(app, authorize, registry, directory):
    source = directory / "issues.json"
    ledger = JsonlEventStore(directory / "imports.jsonl")

    @app.get("/api/tasks")
    def tasks():
        with authorize() as grant:
            if grant.role == "worker":
                abort(403)
            try:
                projects, history = registry.load()
                events = read_events(ledger)
                active = registry.active_account_ids()
                return jsonify(
                    mode="isolated",
                    projects=[
                        task_view(source, p, history, events, active)
                        for key, p in projects.items()
                        if grant.role == "admin" or key in grant.projects
                    ],
                )
            except (OSError, ValueError, KeyError, TypeError, RecursionError, MadkError):
                return jsonify(error="unavailable"), 503

    @app.route("/api/intake/<project>", methods=["GET", "POST"])
    def intake(project):
        with authorize(admin=True) as grant:
            try:
                projects, history = registry.load()
                if project not in projects:
                    abort(404)
                p = projects[project]
                rows, issues, revision, digest, github = preview(source, p, history)
                events = read_events(ledger)
                matches = current(events, project, digest)
                active = p["members"].get(p["leader"]) in registry.active_account_ids()
                if request.method != "POST":
                    return jsonify(
                        mode="isolated",
                        version=revision,
                        issues=display_issues(issues),
                        github=github,
                        digest=digest,
                        leader=p["leader"],
                        active=active,
                        records=[
                            {
                                "event": e["event_id"],
                                "actor": e["actor_id"],
                                "time": e["recorded_at"],
                                "action": e["payload"]["action"],
                                "ref": e["payload"]["ref"],
                            }
                            for e in matches
                        ],
                    )
                try:
                    c = json.loads(request.get_data(), object_pairs_hook=unique_keys)
                except (ValueError, RecursionError):
                    abort(400)
                if (
                    not isinstance(c, dict)
                    or set(c) != {"action", "digest", "ref"}
                    or c["action"] not in ("import", "confirm")
                ):
                    abort(400)
                action = c["action"]
                if c["digest"] != digest or len(matches) != (0 if action == "import" else 1):
                    raise ConflictError
                if action == "import":
                    if c["ref"] is not None:
                        abort(400)
                elif (
                    not active
                    or matches[0]["payload"]["action"] != "import"
                    or not any(i["ref"] == c["ref"] and i["priority"] for i in issues)
                ):
                    raise ConflictError
                event = uuid4().hex
                now = datetime.now(UTC).isoformat()
                ledger.append(
                    {
                        "schema_version": "1.0",
                        "event_id": event,
                        "event_type": "pilot." + action,
                        "actor_id": grant.actor,
                        "project_id": project,
                        "aggregate_type": "intake",
                        "aggregate_id": digest,
                        "occurred_at": now,
                        "recorded_at": now,
                        "expected_revision": len(events),
                        "idempotency_key": event,
                        "payload": {
                            **c,
                            "version": revision,
                            "leader": p["leader"],
                            "issues": rows if action == "import" else [],
                            **({"github": github} if github and action == "import" else {}),
                        },
                    },
                    expected_revision=len(events),
                )
                return jsonify(event=event)
            except ConflictError:
                return jsonify(error="conflict"), 409
            except (OSError, ValueError, KeyError, TypeError, RecursionError, MadkError):
                return jsonify(error="unavailable"), 503
