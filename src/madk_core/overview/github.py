"""Generate one private Project overview using only GETs at a pinned revision."""

import json
import re
from collections import Counter
from datetime import UTC, datetime, timedelta
from urllib.request import HTTPRedirectHandler, build_opener

from ..historical import cancelled
from ..decisions import check_lease_sources, verify_handoff_release
from ..enums import EventType, SessionStatus
from ..github_adapter import GitHubProjectAdapter, _validate_assignment_packet, _validate_id
from ..github_client import GitHubClient
from ..read_access import Authority, Grant, ReadAPI
from . import project_data
from .evidence import attach_evidence, checkpoint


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
    check_lease_sources(events)
    terminal = cancelled(events)
    project = config["project_id"]
    agents = {a["agent_id"]: a["status"] for a in registry["agents"]}
    _check(len(agents) == len(registry["agents"]) and config["leader"]["agent_id"] in agents)
    tasks = {}
    sessions = {}
    delivered = {}
    pending_handoffs = {}
    states = {}
    leases = {}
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
        if kind == "session.status_changed":
            _check(
                event["aggregate_type"] == "session"
                and event["actor_id"] in (sessions[key], config["leader"]["agent_id"])
                and data.get("session_id", key) == key
                and data.get("agent_id", sessions[key]) == sessions[key]
                and (states.get(key) != "ended" or data["status"] == "ended")
            )
            states[key] = SessionStatus(data["status"]).value
            continue
        if kind == "lease.released":
            _check(event["aggregate_type"] == "execution_lease")
            key = data["assignment_id"]
            row = tasks[key]
            if key in terminal:
                _check(row["status"] == "handed_off")
                row.update(status="cancelled", lease_status="released")
                continue
            if row["status"] == "handed_off":
                _check(row["lease_status"] != "released")
                verify_handoff_release(event, pending_handoffs[key], config["leader"]["agent_id"])
                row["lease_status"] = "released"
                continue
            _check(
                event["aggregate_id"] == leases.get(key, "delivery-" + key)
                and key in delivered
                and checkpoint(delivered[key])
                and data == dict(
                    delivered[key], reason="pr_created", stopped_session=row["session_id"]
                )
                and row["status"] == "active"
                and event["actor_id"] == config["leader"]["agent_id"]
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
                and packet.get("delivery_repository") == data.get("delivery_repository")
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
        elif kind == "assignment.started":
            row = tasks[key]
            sid, lease = data["session_id"], data["lease_id"]
            _validate_id(lease, "lease_id")
            _check(
                row["status"] in ("active", "reserved")
                and row["session_id"] is None
                and data.get("assignment_id", key) == key
                and sessions.get(sid) == worker
                and states.get(sid) != "ended"
                and event["actor_id"] in (worker, config["leader"]["agent_id"])
                and lease not in leases.values()
            )
            leases[key] = lease
            row.update(status="active", session_id=sid, lease_status="held")
        elif kind in ("assignment.handed_off", "assignment.delivered"):
            row = tasks[key]
            sid = data["from_session_id"]
            _check(
                row["status"] == "active"
                and key not in delivered
                and row["session_id"] in (None, sid)
                and data.get("assignment_id", key) == key
                and sessions[sid] == event["actor_id"] == worker
                and packet["issue_ref"] == data["issue_ref"]
                and packet["branch"] == data["branch"]
            )
            row["session_id"] = sid
            if kind == "assignment.handed_off":
                row["status"] = "handed_off"
                pending_handoffs[key] = event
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
            {
                "project_id": project,
                "session_id": sid,
                "agent_id": agent,
                "status": states.get(sid, "unknown"),
            }
            for sid, agent in sessions.items()
        ],
    }


def _activity(events):
    """Export only minute counts. Missing timestamps must not imply zero activity."""
    counts = Counter()
    for event in events:
        if not event.get("recorded_at"):
            return None
        stamp = datetime.fromisoformat(event["recorded_at"])
        if stamp.tzinfo is None:
            return None
        counts[int(stamp.timestamp() // 60)] += 1
    return dict(counts)


def github_snapshot(client, repository, previous=None, handoffs=None):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9][A-Za-z0-9_.-]*", repository):
        raise ValueError("Expected owner/repository")
    adapter = GitHubProjectAdapter(client, repository)
    adapter.require_private_project()
    revision = client.get_json(f"/repos/{repository}/commits/HEAD")["sha"]
    _check(re.fullmatch(r"[0-9a-f]{40}", revision))
    adapter.project_branch = revision
    if (
        previous
        and previous["revision"] == revision
        and not any(
            row.get("evidence", {}).get("report") == "unavailable"
            for row in previous["assignments"]
        )
    ):
        return previous
    config = adapter.load_project_config()
    if previous:
        _check(config["project_id"] == previous["project_id"])
    registry = adapter.load_agents_registry()
    events = adapter.read_events()
    packets = _packets(adapter, config)
    snapshot = _project(config, registry, packets, events)
    project = config["project_id"]
    now = datetime.now(UTC).replace(microsecond=0)
    # Scope the existing in-process read API to exactly the selected project.
    authority = Authority(leaders={}, clock=lambda: now)
    authority.provision("export", Grant("admin", frozenset({project})))
    session = authority.issue("export", ttl=timedelta(minutes=1))
    try:
        data = project_data(ReadAPI(authority, snapshot), session, [project])[project]
        reports = attach_evidence(adapter, config, packets, events, data)
        if handoffs is not None:
            # Kept outside the shared projection, cached with this revision only.
            handoffs.clear()
            handoffs.update(reports)
        if "outcome_control" in config.get("policies", {}):
            from ..control import project_state
            report = project_state(config["policies"])
            for assignment in data["assignments"]:
                item = report["items"].get(assignment["issue_ref"])
                if assignment["lease_status"] == "released":
                    continue
                if item and item["reason"] in ("ready", "resume") and assignment["status"] in (
                    "active", "reserved", "delivered", "handed_off"
                ):
                    item["reason"] = "occupied"
            data["outcomes"] = report
        dispatch = config.get("policies", {}).get("dispatch", {}).get("paused")
        return dict(
            data,
            revision=revision,
            event_count=len(events),
            activity=_activity(events),
            repositories=[r["full_name"] for r in config["repositories"]],
            paused=dispatch if type(dispatch) is bool else None,
            leader=config["leader"]["agent_id"],
            recent=[
                {"type": e["event_type"], "time": datetime.fromisoformat(e["recorded_at"]).isoformat()}
                for e in reversed(events[-30:])
                if e.get("recorded_at") and e["event_type"] in EventType._value2member_map_
            ],
        )
    finally:
        authority.logout(session)
