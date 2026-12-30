"""One explicit read-only GitHub sweep for the administrator's local inbox."""

import json
import re

from ..errors import MadkError
from ..github_adapter import GitHubProjectAdapter
from ..models import utc_now
from ..worker_host.claim import _head
from . import RegistrySync, _require_project

# Maximum retained event payloads across the fixed source list of a watch.
_HISTORY_BYTES = 8 * 1024 * 1024


def _binding(client, owner, repository, repo_id):
    user = client.get_json("/user")
    if type(user.get("id")) is not int or user["id"] != owner:
        raise ValueError("GitHub user changed")
    meta = client.get_json(f"/repos/{repository}")
    if not (
        type(meta.get("id")) is int
        and str(meta["id"]) == repo_id
        and meta.get("private") is True
        and meta.get("visibility") == "private"
        and meta.get("full_name", "").casefold() == repository.casefold()
    ):
        raise ValueError("Source binding changed")


def _read(client, owner, project, repository, repo_id, previous):
    _binding(client, owner, repository, repo_id)
    live = GitHubProjectAdapter(client, repository)
    head = _head(live)
    # Only immutable inputs can be reused. Both live checks also bracket a hit.
    if previous is not None and previous[0] == head:
        events = json.loads(previous[1])
    else:
        pinned = GitHubProjectAdapter(client, repository, project_branch=head)
        if pinned.load_project_config()["project_id"] != project:
            raise ValueError("Wrong project")
        events = pinned.read_events()
        if not events or any(e["project_id"] != project for e in events):
            raise ValueError("Missing or foreign history")
    if _head(live) != head:
        raise ValueError("Project moved")
    _binding(client, owner, repository, repo_id)
    return head, events


def _sources(owner, sources):
    projects = set()
    repositories = set()
    ids = set()
    if not sources or type(owner) is not int or owner <= 0:
        raise ValueError("Expected sources and user ID")
    for project, repo, repo_id in sources:
        _require_project(project)
        if not (
            re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", project)
            and re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", repo)
            and repo.split("/")[1] not in (".", "..")
            and re.fullmatch("[1-9][0-9]*", repo_id)
            and project not in projects
            and repo.casefold() not in repositories
            and repo_id not in ids
        ):
            raise ValueError("Ambiguous source")
        projects.add(project)
        repositories.add(repo.casefold())
        ids.add(repo_id)


def _unavailable(sync, project):
    sync.enqueue_unavailable(project)
    sync.recover()


def sweep(sync: RegistrySync, client, owner, sources):
    """Read a complete snapshot per source. Never infer release from an absent event."""
    _sources(owner, sources)
    return _sweep(sync, client, owner, sources, None)


def watch(sync: RegistrySync, client, owner, sources):
    """Keep the last verified input per project for one fixed set of bindings."""
    sources = tuple(tuple(source) for source in sources)
    _sources(owner, sources)
    history = {}
    while True:
        yield _sweep(sync, client, owner, sources, history)


def _sweep(sync, client, owner, sources, history):
    sync.recover()
    result = []
    for project, repo, repo_id in sources:
        row = {"project": project, "status": "unavailable", "revision": None, "events": None}
        result.append(row)
        # Remove first so every failure, including a rejected local replay, evicts it.
        prior = history.pop(project, None) if history is not None else None
        try:
            head, events = _read(client, owner, project, repo, repo_id, prior)
            previous = sync.report(project)["sync"]
            if len(events) < max(previous["cursor"], previous["head_revision"] or 0):
                raise ValueError("Shortened history")
            job = sync.enqueue(
                project,
                enumerate(events, 1),
                through_revision=len(events),
                synced_at=utc_now(),
                repository_id=repo_id,
            )
        except (
            MadkError,
            ValueError,
            KeyError,
            AttributeError,
            TypeError,
            OSError,
            RecursionError,
        ):
            _unavailable(sync, project)
            continue
        outcomes = sync.recover()
        source = sync.report(project)["sync"]
        if not (
            any(r["job_id"] == job and r["state"] == "applied" for r in outcomes)
            and source["status"] == "current"
            and source["cursor"] == source["head_revision"] == len(events)
        ):
            _unavailable(sync, project)
            continue
        if history is not None:
            if prior is not None and prior[0] == head:
                history[project] = prior
            else:
                payload = json.dumps(events, separators=(",", ":")).encode("ascii")
                if len(payload) <= _HISTORY_BYTES // len(sources):
                    history[project] = (head, payload)
        # Assignment-only repositories do not prove Worker execution or release.
        managed = any(e["event_type"] == "assignment.created" for e in events)
        row.update(
            revision=head,
            events=len(events),
            status="review_assignments" if managed else "imported",
        )
    return {"version": 1, "authorization": False, "projects": result}
