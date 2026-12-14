"""Generate one private Project overview using only GETs at a pinned revision."""

import json
import re
from datetime import UTC, datetime, timedelta
from urllib.request import HTTPRedirectHandler, build_opener

from ..github_adapter import GitHubProjectAdapter, _validate_assignment_packet
from ..github_client import GitHubClient
from ..web_access import Authority, Grant, ReadAPI
from . import render


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class SnapshotClient(GitHubClient):
    def __init__(self, token):
        super().__init__(token, opener=build_opener(_NoRedirect()).open)

    def request_json(self, method, path, *, params=None, payload=None):
        if method != "GET" or payload is not None:
            raise PermissionError("Read-only snapshot")
        return super().request_json(method, path, params=params)


def _check(condition):
    if not condition:
        raise ValueError("Inconsistent project snapshot")


def _packets(adapter, config):
    repo = adapter.project_repository
    ref = adapter.project_branch
    directory = ".madk/assignments"
    entries = adapter.client.get_json(f"/repos/{repo}/contents/{directory}", params={"ref": ref})
    # Contents silently caps a directory listing at 1,000 entries.
    _check(isinstance(entries, list) and len(entries) < 1000)
    allowed = {item["full_name"].casefold() for item in config["repositories"]}
    packets = {}
    for entry in entries:
        name = entry["name"]
        _check(entry["type"] == "file" and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*\.json", name))
        file = adapter.client.get_contents(repo, f"{directory}/{name}", ref=ref)
        packet = json.loads(file.content)
        _validate_assignment_packet(packet)
        key = packet["assignment_id"]
        _check(
            name == key + ".json"
            and key not in packets
            and packet["project_id"] == config["project_id"]
            and packet["issue_ref"].split("#")[0].casefold() in allowed
        )
        packets[key] = packet
    return packets


def _project(config, registry, packets, events):
    project = config["project_id"]
    agents = {a["agent_id"]: a["status"] for a in registry["agents"]}
    _check(len(agents) == len(registry["agents"]) and config["leader"]["agent_id"] in agents)
    tasks = {}
    sessions = {}
    delivered = {}
    for event in events:
        _check(event["project_id"] == project)
        kind, key, data = event["event_type"], event["aggregate_id"], event["payload"]
        if kind == "session.registered":
            _check(
                event["aggregate_type"] == "session"
                and key == data["session_id"]
                and key not in sessions
                and data["agent_id"] == event["actor_id"]
            )
            sessions[key] = data["agent_id"]
            continue
        if kind == "lease.released":
            _check(event["aggregate_type"] == "execution_lease")
            key = data["assignment_id"]
            row = tasks[key]
            _check(
                event["aggregate_id"] == "delivery-" + key
                and key in delivered
                and all(data.get(k) == v for k, v in delivered[key].items())
                and row["status"] == "active"
                and event["actor_id"] == config["leader"]["agent_id"]
                and row["session_id"] == data["stopped_session"]
                and row["lease_status"] != "released"
            )
            row.update(status="in_review", lease_status="released")
            continue
        if event["aggregate_type"] != "assignment":
            continue
        packet = packets[key]
        worker = packet["preferred_worker_agent_id"]
        if kind == "assignment.created":
            _check(
                key not in tasks
                and worker in agents
                and packet["created_by_leader"] == event["actor_id"]
                and packet["assignment_type"] in ("active", "reserved")
                and all(
                    data[k] == packet[k]
                    for k in (
                        "assignment_type",
                        "branch",
                        "issue_ref",
                        "preferred_worker_agent_id",
                        "points",
                    )
                )
            )
            tasks[key] = {
                "project_id": project,
                "assignment_id": key,
                "agent_id": worker,
                "issue_ref": packet["issue_ref"],
                "status": packet["assignment_type"],
                "session_id": None,
                "lease_status": "unknown",
            }
        elif kind in ("assignment.handed_off", "assignment.delivered"):
            row = tasks[key]
            sid = data["from_session_id"]
            _check(
                row["status"] == "active"
                and not row["session_id"]
                and sessions[sid] == event["actor_id"] == worker
                and packet["issue_ref"] == data["issue_ref"]
                and packet["branch"] == data["branch"]
            )
            row["session_id"] = sid
            if kind == "assignment.handed_off":
                row["status"] = "handed_off"
            else:
                _check(data["assignment_id"] == key)
                delivered[key] = data
        elif kind == "assignment.cancelled":
            tasks[key]["status"] = "cancelled"
        else:
            raise ValueError("Unsupported assignment transition")
    _check(tasks.keys() == packets.keys())
    workers = []
    for agent, membership in agents.items():
        if agent == config["leader"]["agent_id"] or membership == "pending":
            continue
        workers.append(
            {
                "project_id": project,
                "agent_id": agent,
                "membership": membership,
            }
        )
    return {
        "projects": [{"project_id": project}],
        "workers": workers,
        "assignments": list(tasks.values()),
        "sessions": [
            {"project_id": project, "session_id": sid, "agent_id": agent, "status": "unknown"}
            for sid, agent in sessions.items()
        ],
    }


def _attach_hosts(snapshot, directory):
    """Join local observations by project and registered Worker, never by Session."""
    from ..worker_host.store import HostControl, StateStore

    store = StateStore(directory, read_only=True)
    for row in snapshot["workers"]:
        control = HostControl(store, row["project_id"], row["agent_id"])
        status = control.status()
        # Absent rows and a pause before first run also report stopped.
        if status["heartbeat_at"] is not None:
            row["host"] = status


def github_page(client, repository, live=None, *, host_state_dir=None):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9][A-Za-z0-9_.-]*", repository):
        raise ValueError("Expected owner/repository")
    adapter = GitHubProjectAdapter(client, repository)
    adapter.require_private_project()
    revision = client.get_json(f"/repos/{repository}/commits/HEAD")["sha"]
    _check(re.fullmatch(r"[0-9a-f]{40}", revision))
    adapter.project_branch = revision
    config = adapter.load_project_config()
    registry = adapter.load_agents_registry()
    events = adapter.read_events()
    snapshot = _project(config, registry, _packets(adapter, config), events)
    project = config["project_id"]
    if host_state_dir is not None:
        _attach_hosts(snapshot, host_state_dir)
    # Rounding down would put a just-sampled observation in the future.
    now = datetime.now(UTC)
    # Scope the existing in-process read API to exactly the selected project.
    authority = Authority(leaders={}, clock=lambda: now)
    authority.provision("export", Grant("admin", frozenset({project})))
    session = authority.issue("export", ttl=timedelta(minutes=1))
    try:
        return render(
            ReadAPI(authority, snapshot),
            session,
            [project],
            revision=revision,
            event_count=len(events),
            live=live,
        )
    finally:
        authority.logout(session)
