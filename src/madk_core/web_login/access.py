"""Read a fresh, operator-owned authorization snapshot. Never accept browser roles."""

import hashlib
import json
import re
import time
from dataclasses import dataclass, replace
from pathlib import Path

from flask import abort, jsonify

from ..errors import MadkError


def unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key")
    return result


def identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", value)


def _check(valid):
    if not valid:
        raise ValueError("invalid access policy")


@dataclass(frozen=True)
class Grant:
    revision: str
    actor: str
    role: str
    projects: dict
    targets: tuple[str, ...] = ()


class Policy:
    def __init__(self, path: Path, issuer: str, clock=time.time):
        self.path = path
        self.issuer = issuer
        self.clock = clock

    def resolve(self, subject):
        raw = self.path.read_bytes()
        data = json.loads(raw, object_pairs_hook=unique_keys)
        # Unversioned pilot snapshots retain their original role checks.
        _check(isinstance(data, dict) and data.get("schema_version", "1.0") == "1.0")
        _check(set(data) - {"schema_version"} == {"issuer", "expires", "principals", "projects"})
        _check(
            data["issuer"] == self.issuer
            and type(data["expires"]) is int
            and self.clock() < data["expires"]
        )
        users = data["principals"]
        projects = data["projects"]
        _check(isinstance(users, dict) and isinstance(projects, dict))
        actors = set()
        for key, row in users.items():
            _check(
                key
                and isinstance(row, dict)
                and set(row) == {"actor", "role", "projects", "enabled"}
            )
            _check(identifier(row["actor"]) and row["actor"] not in actors)
            actors.add(row["actor"])
            _check(row["role"] in ("admin", "leader", "worker") and type(row["enabled"]) is bool)
            ids = row["projects"]
            _check(
                isinstance(ids, list)
                and all(identifier(i) and i in projects for i in ids)
                and len(ids) == len(set(ids))
            )
        for pid, project in projects.items():
            _check(
                identifier(pid)
                and isinstance(project, dict)
                and set(project) == {"name", "leader", "members", "enabled"}
            )
            _check(
                isinstance(project["name"], str)
                and 0 < len(project["name"]) <= 100
                and type(project["enabled"]) is bool
            )
            members = project["members"]
            _check(
                isinstance(members, list)
                and all(identifier(m) for m in members)
                and len(members) == len(set(members))
                and project["leader"] in members
            )
        user = users.get(subject)
        if not user or not user["enabled"]:
            return None
        visible = {}
        for pid in user["projects"]:
            p = projects[pid]
            if p["enabled"] and (
                user["role"] == "admin"
                or (user["role"] == "leader" and user["actor"] == p["leader"])
                or (
                    user["role"] == "worker"
                    and user["actor"] in p["members"]
                    and user["actor"] != p["leader"]
                )
            ):
                visible[pid] = {"id": pid, "name": p["name"], "memberCount": len(p["members"])}
        targets = tuple(sorted(actors - {user["actor"]})) if user["role"] == "admin" else ()
        return Grant(hashlib.sha256(raw).hexdigest(), user["actor"], user["role"], visible, targets)


def resolve(policy, subject):
    if policy is None:
        return None
    try:
        return policy.resolve(subject)
    except (OSError, ValueError, TypeError, RecursionError):
        return None


def effective_scope(grant, registry):
    """The catalogue can narrow an explicit grant. It never grants a new role."""
    if grant.role == "admin":
        return grant
    if registry is None:
        return replace(grant, projects={}) if grant.role == "worker" else grant
    try:
        projects, _ = registry.load()
        active = registry.active_account_ids()
    except (MadkError, OSError, TypeError, KeyError, ValueError, RecursionError):
        abort(503)
    visible = {}
    for key, summary in grant.projects.items():
        p = projects.get(key)
        if p is None:
            # Legacy policy-only Leader projects retain their read-only reports.
            if grant.role == "leader":
                visible[key] = summary
            continue
        if p["members"].get(grant.actor) not in active:
            continue
        if (grant.actor == p["leader"]) != (grant.role == "leader"):
            continue
        visible[key] = {"id": key, "name": p["name"], "memberCount": len(p["members"])}
    return replace(grant, projects=visible)


def install_access(app, authorize, enabled):
    @app.get("/api/access")
    def access():
        with authorize() as grant:
            return jsonify(
                role=grant.role,
                projects=list(grant.projects.values()),
                accountAdmin=enabled and grant.role == "admin",
                usageEnabled=enabled and grant.role != "worker",
                workspaceEnabled=enabled,
            )

    @app.get("/api/projects/<project_id>")
    def project(project_id):
        with authorize() as grant:
            if project_id not in grant.projects:
                abort(403)
            return jsonify(grant.projects[project_id])
