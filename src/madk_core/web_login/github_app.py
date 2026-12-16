"""Explicit allowlist for a single read-only GitHub.com App installation."""

import time
from dataclasses import dataclass, field
from threading import Lock

import jwt
import requests
from flask import abort, jsonify, request

from ..errors import ConflictError, MadkError
from .access import identifier
from .coverage import REPO
from .github_public import APP_VERSION, collect, fetch, store_snapshot
from .registry import validate

API = "https://api.github.com"
READ = {"metadata": "read", "issues": "read", "pull_requests": "read"}


def call(session, method, path, status=200, **kwargs):
    response = session.request(method, API + path, allow_redirects=False, timeout=(5, 15), **kwargs)
    if response.status_code != status:
        raise ValueError("GitHub refused request")
    return response.json()


@dataclass(frozen=True)
class Installation:
    app_id: int
    installation_id: int
    owner_id: int
    # Each local project maps to (full_name, immutable repository ID).
    projects: dict
    key: object = field(repr=False)

    def __post_init__(self):
        if not self.projects or not all(
            identifier(project)
            and REPO.fullmatch(repo)
            and repo == repo.lower()
            and type(number) is int
            and number > 0
            for project, (repo, number) in self.projects.items()
        ):
            raise ValueError("Invalid project mapping")

    def snapshot(self, project):
        repo, number = self.projects[project]
        now = int(time.time())
        signed = jwt.encode(
            {"iat": now - 60, "exp": now + 300, "iss": str(self.app_id)},
            self.key(),
            algorithm="RS256",
        )
        with requests.Session() as session:
            session.trust_env = False
            session.headers.update(
                {"Authorization": "Bearer " + signed, "Accept": "application/vnd.github+json"}
            )
            path = f"/app/installations/{self.installation_id}"
            grant = call(session, "GET", path)
            if (
                grant["app_id"] != self.app_id
                or grant["id"] != self.installation_id
                or grant["account"]["id"] != self.owner_id
                or grant["suspended_at"] is not None
                or grant["repository_selection"] != "selected"
                or grant["permissions"] != READ
            ):
                raise ValueError("Unexpected installation")
            result = call(
                session,
                "POST",
                path + "/access_tokens",
                201,
                json={"repository_ids": [number], "permissions": READ},
            )
            session.headers["Authorization"] = "Bearer " + result["token"]
            try:
                if result["permissions"] != READ:
                    raise ValueError("Unexpected permissions")
                listing = call(session, "GET", "/installation/repositories")
                (row,) = listing["repositories"]
                if (
                    listing["total_count"] != 1
                    or row["id"] != number
                    or row["full_name"].lower() != repo
                    or row["owner"]["id"] != self.owner_id
                ):
                    raise ValueError("Unexpected repository")
                snapshot = collect(repo, lambda name, page: fetch(session, name, page))
                snapshot["schema_version"] = APP_VERSION
                snapshot["repository_id"] = number
                snapshot["installation_id"] = self.installation_id
                return snapshot
            finally:
                session.delete(
                    API + "/installation/token", allow_redirects=False, timeout=(3, 5)
                ).raise_for_status()


def install_reader(app, authorize, registry, reader):
    syncing = Lock()

    @app.post("/api/github-import/<project>")
    def github_import(project):
        with authorize(admin=True):
            if project not in reader.projects:
                abort(404)
            repo, _ = reader.projects[project]
            version = request.get_json()
            if type(version) is not int or version < 0:
                abort(400)
        if not syncing.acquire(blocking=False):
            return jsonify(error="conflict"), 409
        try:
            snapshot = reader.snapshot(project)
            # Recheck policy, session and registry after network I/O.
            with authorize(admin=True) as grant:
                projects, history = registry.load()
                if len(history) != version:
                    raise ConflictError
                if project not in projects:
                    command = {
                        "action": "create",
                        "version": version,
                        "project": project,
                        "name": repo.split("/")[1],
                        "repos": [repo],
                    }
                    validate(command)
                    registry.change(command, grant.actor)
                elif projects[project]["repos"] != [repo]:
                    raise ConflictError
                issues, pulls = store_snapshot(registry.accounts.directory, project, repo, snapshot)
                return jsonify(issues=issues, pulls=pulls, observed=snapshot["observed"])
        except ConflictError:
            return jsonify(error="conflict"), 409
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            MadkError,
            jwt.PyJWTError,
            RecursionError,
        ):
            return jsonify(error="unavailable"), 503
        finally:
            syncing.release()
