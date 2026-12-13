"""Conservative offline inspection of committed MADK assignment evidence."""

import hashlib
import json

from ..config import validate_project_config
from ..delivery import _validate as validate_delivery
from ..delivery import predecessor
from ..errors import ConflictError, MadkError
from ..github_adapter import (
    _parse_event_manifest,
    _parse_event_partition,
    _validate_assignment_packet,
    _validate_handoff_report,
    _validate_id,
    _validate_unique_event_history,
)


class Finding(Exception):
    def __init__(self, status, reason):
        self.status = status
        self.reason = reason


def _check(condition, reason):
    if not condition:
        raise Finding("unknown", reason)


def _block(reason):
    raise Finding("blocked", reason)


def _document(read, path):
    data = json.loads(read(path))
    _check(isinstance(data, dict), "invalid_artifact")
    return data


def _project(read):
    for name in (".madk/project.yml", ".madk/project.yaml", ".madk/project.json"):
        try:
            text = read(name)
        except FileNotFoundError:
            continue
        if name.endswith(".json"):
            config = json.loads(text)
        else:
            try:
                import yaml
            except ImportError:
                raise Finding("unknown", "yaml_unavailable") from None
            try:
                config = yaml.safe_load(text)
            except yaml.YAMLError:
                raise Finding("unknown", "invalid_project") from None
        _check(isinstance(config, dict) and not validate_project_config(config), "invalid_project")
        return config
    raise Finding("unknown", "project_missing")


def _history(read, project):
    manifest = _parse_event_manifest(read(".madk/events/manifest.json"))
    _check(manifest["project_id"] == project, "project_mismatch")
    events = []
    for name in manifest["partitions"]:
        raw = read(f".madk/events/partitions/{name}.json")
        part = _parse_event_partition(raw)
        _check(
            part["project_id"] == project
            and part["partition_id"] == name
            and part["first_revision"] == len(events) + 1
            and (name == manifest["active_partition_id"] or part["state"] == "sealed")
            and len(raw.encode()) <= manifest["partition_size_limit_bytes"],
            "partition_conflict",
        )
        for event in part["events"]:
            expected = event.get("expected_revision")
            _check(
                event.get("project_id") == project
                and event.get("schema_version") == "1.0"
                and isinstance(event.get("payload"), dict)
                and all(
                    isinstance(event.get(key), str) and event[key]
                    for key in ("event_type", "aggregate_type", "aggregate_id", "actor_id")
                )
                and (expected is None or type(expected) is int and expected == len(events)),
                "event_conflict",
            )
            events.append(event)
    try:
        _validate_unique_event_history(events)
    except MadkError:
        raise Finding("unknown", "event_replay_or_invalid_identity") from None
    return events


def _handoff(read, event, doc):
    payload = event["payload"]
    handoff_id = payload.get("handoff_id")
    _validate_id(handoff_id, "handoff_id")
    evidence = _document(read, f".madk/handoffs/{handoff_id}.json")
    _validate_handoff_report(evidence)
    _check(
        evidence["handoff_id"] == handoff_id
        and evidence["assignment_id"] == event["aggregate_id"]
        and all(evidence[k] == doc[k] for k in ("branch", "issue_ref", "project_id"))
        and all(evidence[k] == payload.get(k) for k in ("checkpoint_commit", "from_session_id")),
        "handoff_conflict",
    )


def _delivery(read, doc, delivered, released):
    key = doc["assignment_id"]
    report = _document(read, f".madk/deliveries/{key}.json")
    validate_delivery(report, key)
    payload = {
        k: report[k]
        for k in (
            "assignment_id",
            "from_session_id",
            "issue_ref",
            "branch",
            "checkpoint_commit",
            "pr_url",
        )
    }
    payload["report_sha256"] = hashlib.sha256(
        json.dumps(report, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    _check(
        all(report[k] == doc[k] for k in ("project_id", "issue_ref", "branch"))
        and delivered["actor_id"] == doc["preferred_worker_agent_id"]
        and delivered["idempotency_key"] == f"assignment.delivered:{key}"
        and delivered["payload"] == payload,
        "delivery_conflict",
    )
    if released is not None:
        _check(
            released["aggregate_type"] == "execution_lease"
            and released["aggregate_id"] == f"delivery-{key}"
            and released["actor_id"] == doc["created_by_leader"]
            and released["idempotency_key"] == f"lease.released:{key}"
            and released["payload"]
            == dict(payload, reason="pr_created", stopped_session=report["from_session_id"]),
            "release_conflict",
        )


def _selected(read, events, doc, worker, key):
    issue_events = [
        e
        for e in events
        if e["aggregate_type"] == "assignment" and e["payload"].get("issue_ref") == doc["issue_ref"]
    ]
    related = [
        e for e in events if e["aggregate_type"] == "assignment" and e["aggregate_id"] == key
    ]
    created = [e for e in related if e["event_type"] == "assignment.created"]
    _check(len(created) == 1, "assignment_creation_unverified")
    entry = created[0]
    _check(
        entry["actor_id"] == doc["created_by_leader"]
        and all(
            entry["payload"].get(k) == doc[k]
            for k in ("issue_ref", "branch", "assignment_type", "preferred_worker_agent_id")
        )
        and related[0] == entry,
        "assignment_event_conflict",
    )
    try:
        previous = predecessor(issue_events[: issue_events.index(entry)], entry)
    except ConflictError:
        raise Finding("unknown", "handoff_chain_conflict") from None
    if previous is not None:
        _handoff(read, previous, doc)
    handoffs = [e for e in related if e["event_type"] == "assignment.handed_off"]
    if handoffs:
        _check(len(handoffs) == 1 and handoffs[0]["actor_id"] == worker, "handoff_conflict")
        _handoff(read, handoffs[0], doc)
        _block("handed_off")

    deliveries = [e for e in related if e["event_type"] == "assignment.delivered"]
    releases = [
        e
        for e in events
        if e["event_type"] == "lease.released"
        and (e["payload"].get("assignment_id") == key or e["aggregate_id"] == f"delivery-{key}")
    ]
    if deliveries or releases:
        _check(len(deliveries) == 1 and len(releases) <= 1, "release_or_delivery_unverified")
        if releases:
            _check(
                events.index(releases[0]) > events.index(deliveries[0]), "release_order_conflict"
            )
        _delivery(read, doc, deliveries[0], releases[0] if releases else None)
        _block("released" if releases else "delivered")

    _check(
        not any(
            e["event_type"] == "assignment.created"
            for e in issue_events[issue_events.index(entry) + 1 :]
        ),
        "competing_assignment",
    )
    if doc["assignment_type"] != "active":
        _block("reserved_or_rework")
    if any(
        e["event_type"]
        in {
            "assignment.cancelled",
            "assignment.started",
            "assignment.pr_created",
            "assignment.completed",
            "assignment.reserved",
        }
        for e in related[1:]
    ):
        _block("assignment_not_new")
    _check(len(related) == 1, "unrecognized_assignment_transition")


def audit(read, worker, assignment):
    try:
        _validate_id(worker, "worker")
        _validate_id(assignment, "assignment")
        config = _project(read)
        doc = _document(read, f".madk/assignments/{assignment}.json")
        _validate_assignment_packet(doc)
        _check(
            doc["assignment_id"] == assignment
            and doc["project_id"] == config["project_id"]
            and doc.get("created_by_leader") == config["leader"]["agent_id"]
            and doc["issue_ref"].split("#")[0].lower()
            in {repo["full_name"].lower() for repo in config["repositories"]},
            "assignment_scope_conflict",
        )
        if doc.get("preferred_worker_agent_id") != worker:
            _block("wrong_worker")
        if worker == config["leader"]["agent_id"] and config["leader"]["mode"] == "manager_only":
            _block("manager_only")
        events = _history(read, config["project_id"])
        _selected(read, events, doc, worker, assignment)
        _check(
            not any(
                event["event_type"] == "assignment.created"
                and event["aggregate_type"] == "assignment"
                and event["aggregate_id"] != assignment
                and event["payload"].get("assignment_type") == "active"
                and event["payload"].get("preferred_worker_agent_id") == worker
                for event in events
            ),
            "other_worker_assignment_unreconciled",
        )

        sessions = {
            e["aggregate_id"]
            for e in events
            if e["event_type"] == "session.registered"
            and e["aggregate_type"] == "session"
            and (e["actor_id"] == worker or e["payload"].get("agent_id") == worker)
        }
        latest = {}
        for event in events:
            if (
                event["event_type"] == "session.status_changed"
                and event["aggregate_id"] in sessions
            ):
                latest[event["aggregate_id"]] = event["payload"].get("status")
        _check("unknown" not in latest.values(), "session_unknown")
        return {"status": "needs_live_check", "reason": "local_checks_matched"}
    except Finding as exc:
        return {"status": exc.status, "reason": exc.reason}
    except FileNotFoundError:
        return {"status": "unknown", "reason": "missing_committed_evidence"}
    except (OSError, ValueError, TypeError, KeyError, MadkError, RecursionError):
        return {"status": "unknown", "reason": "invalid_or_unreadable_evidence"}
