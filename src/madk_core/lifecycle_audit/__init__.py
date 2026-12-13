"""Read-only audit of the fixed supervised two-Worker exercise."""

import hashlib
import json
import re

from ..delivery import _validate as validate_delivery
from ..errors import MadkError
from ..github_adapter import (
    _parse_event_manifest,
    _parse_event_partition,
    _validate_assignment_packet,
    _validate_handoff_report,
    _validate_unique_event_history,
)
from ..pr_evidence import BASE_BRANCH, CHECKPOINT_SHA, HEAD_BRANCH, HEAD_SHA
from ..pr_evidence.transport import NUMBER, REPOSITORY

ISSUE = f"{REPOSITORY}#3"
PR_URL = f"https://github.com/{REPOSITORY}/pull/{NUMBER}"
PROJECT = "madk-live-integration"
ROOT = ".madk/"


class Finding(Exception):
    def __init__(self, status, reason):
        self.status, self.reason = status, reason


def require(condition, reason):
    if not condition:
        raise Finding("conflict", reason)


def identifier(value):
    require(
        isinstance(value, str)
        and value not in {".", ".."}
        and re.fullmatch(r"[A-Za-z0-9_.-]+", value),
        "invalid_id",
    )
    return value


def read_document(read, path):
    data = json.loads(read(ROOT + path))
    require(isinstance(data, dict), "invalid_artifact")
    return data


def history(read):
    manifest = _parse_event_manifest(read(ROOT + "events/manifest.json"))
    require(manifest["project_id"] == PROJECT, "wrong_project")
    events = []
    for name in manifest["partitions"]:
        raw = read(ROOT + f"events/partitions/{name}.json")
        partition = _parse_event_partition(raw)
        require(
            partition["project_id"] == PROJECT
            and partition["partition_id"] == name
            and partition["first_revision"] == len(events) + 1
            and (name == manifest["active_partition_id"] or partition["state"] == "sealed")
            and len(raw.encode()) <= manifest["partition_size_limit_bytes"],
            "partition_conflict",
        )
        for event in partition["events"]:
            expected = event.get("expected_revision")
            require(
                event.get("project_id") == PROJECT
                and event.get("schema_version") == "1.0"
                and isinstance(event.get("payload"), dict)
                and (expected is None or type(expected) is int and expected == len(events)),
                "event_conflict",
            )
            events.append(event)
    try:
        _validate_unique_event_history(events)
    except MadkError:
        raise Finding("conflict", "event_replay_or_invalid_identity") from None
    return events


def packet(read, event):
    key = identifier(event.get("aggregate_id"))
    doc = read_document(read, f"assignments/{key}.json")
    _validate_assignment_packet(doc)
    worker = identifier(doc.get("preferred_worker_agent_id"))
    leader = identifier(doc.get("created_by_leader"))
    payload = event["payload"]
    require(
        doc["assignment_id"] == key
        and doc["project_id"] == PROJECT
        and doc["issue_ref"] == ISSUE
        and doc["branch"] == HEAD_BRANCH
        and doc["assignment_type"] == "active"
        and event.get("actor_id") == leader
        and leader != worker
        and all(
            payload.get(k) == doc[k]
            for k in ("issue_ref", "branch", "assignment_type", "preferred_worker_agent_id")
        ),
        "assignment_conflict",
    )
    return key, worker, leader


def one(events, kind, predicate):
    matches = [e for e in events if e.get("event_type") == kind and predicate(e)]
    if not matches:
        raise Finding("missing", "event_missing")
    require(len(matches) == 1, "duplicate_event")
    return matches[0]


def session(events, sid, worker, before):
    event = one(events, "session.registered", lambda e: e.get("aggregate_id") == sid)
    require(
        event.get("aggregate_type") == "session"
        and event.get("actor_id") == worker
        and event["payload"].get("agent_id") == worker
        and event["payload"].get("session_id") == sid
        and events.index(event) < events.index(before),
        "session_binding_conflict",
    )


def audit(read, summary, revision):
    checks = {}

    def step(name, action):
        try:
            result = action()
        except Finding as exc:
            checks[name] = {"status": exc.status, "reason": exc.reason}
        except FileNotFoundError:
            checks[name] = {"status": "missing", "reason": "artifact_missing"}
        except (OSError, MadkError, ValueError, KeyError, TypeError):
            checks[name] = {"status": "unknown", "reason": "unreadable_or_invalid"}
        else:
            checks[name] = {"status": "confirmed", "reason": "matched"}
            return result
        return None

    def public():
        if not isinstance(summary, dict) or summary.get("status") not in ("match", "mismatch"):
            raise Finding("unknown", "public_summary_unverified")
        require(
            summary.get("status") == "match"
            and summary.get("pr_state") == "open"
            and summary.get("head_sha") == HEAD_SHA
            and summary.get("checkpoint_sha") == CHECKPOINT_SHA
            and summary.get("reason") == "checkpoint_chain_verified",
            "public_summary_conflict",
        )
        return True

    public_ok = step("public_pr", public)

    def project():
        marker = read_document(read, "live-test-fixture.json")
        require(
            marker.get("schema_version") == "1.0"
            and marker.get("fixture_type") == "madk-live-project-fixture"
            and marker.get("project_repository") == "weiyuzzz/madk-live-project"
            and marker.get("business_repository") == REPOSITORY,
            "fixture_conflict",
        )
        return True

    project_ok = step("project", project)
    events = step("manifest_history", lambda: history(read)) if project_ok else None

    def need(value):
        if value is None:
            raise Finding("unknown", "prerequisite_unverified")
        return value

    def assignments():
        records = need(events)
        relevant = [
            e
            for e in records
            if e.get("aggregate_type") == "assignment"
            and e["payload"].get("issue_ref") == ISSUE
            and e.get("event_type") in ("assignment.created", "assignment.handed_off")
        ]
        created = [e for e in relevant if e["event_type"] == "assignment.created"]
        if len(created) < 2:
            raise Finding("missing", "two_assignments_required")
        require(len(created) == 2, "unexpected_assignment_history")
        return packet(read, created[0]), packet(read, created[1]), created, relevant

    pair = step("issue_assignments", assignments)

    def handoff():
        (old, mac, leader), (new, windows, next_leader), created, relevant = need(pair)
        require(
            old != new and mac != windows and leader == next_leader, "transfer_identity_conflict"
        )
        event = one(relevant, "assignment.handed_off", lambda e: e.get("aggregate_id") == old)
        data = event["payload"]
        handoff_id = identifier(data.get("handoff_id"))
        sid = identifier(data.get("from_session_id"))
        doc = read_document(read, f"handoffs/{handoff_id}.json")
        _validate_handoff_report(doc)
        require(
            relevant == [created[0], event, created[1]]
            and event.get("actor_id") == mac
            and data.get("branch") == HEAD_BRANCH
            and data.get("checkpoint_commit") == CHECKPOINT_SHA
            and doc["project_id"] == PROJECT
            and doc["issue_ref"] == ISSUE
            and doc["assignment_id"] == old
            and doc["handoff_id"] == handoff_id
            and doc["from_session_id"] == sid
            and doc["branch"] == HEAD_BRANCH
            and doc["checkpoint_commit"] == CHECKPOINT_SHA
            and doc["checkpoint_pushed"] is True,
            "handoff_conflict",
        )
        session(events, sid, mac, event)
        return sid

    mac_session = step("mac_handoff", handoff)

    def delivery():
        _, (new, _, _), _, _ = need(pair)
        doc = read_document(read, f"deliveries/{new}.json")
        validate_delivery(doc, new)
        require(
            doc["project_id"] == PROJECT
            and doc["issue_ref"] == ISSUE
            and doc["branch"] == HEAD_BRANCH
            and doc["base"] == BASE_BRANCH
            and doc["checkpoint_commit"] == HEAD_SHA
            and doc["pr_url"] == PR_URL,
            "delivery_artifact_conflict",
        )
        payload = {
            k: doc[k]
            for k in (
                "assignment_id",
                "issue_ref",
                "branch",
                "checkpoint_commit",
                "from_session_id",
                "pr_url",
            )
        }
        payload["report_sha256"] = hashlib.sha256(
            json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        return payload

    document = step("delivery_artifact", delivery)

    def delivered():
        _, (new, windows, _), created, _ = need(pair)
        payload = need(document)
        event = one(events, "assignment.delivered", lambda e: e.get("aggregate_id") == new)
        require(
            event.get("aggregate_type") == "assignment"
            and event.get("actor_id") == windows
            and event.get("idempotency_key") == f"assignment.delivered:{new}"
            and event["payload"] == payload
            and events.index(created[1]) < events.index(event),
            "delivery_event_conflict",
        )
        return event

    delivered_event = step("delivery_event", delivered)

    def continuation():
        _, (_, windows, _), _, _ = need(pair)
        event = need(delivered_event)
        sid = identifier(event["payload"]["from_session_id"])
        require(sid != need(mac_session), "session_reused")
        session(events, sid, windows, event)
        return sid

    windows_session = step("windows_continuation", continuation)

    def release():
        _, (new, _, leader), _, _ = need(pair)
        event = one(
            events,
            "lease.released",
            lambda e: (
                e.get("aggregate_id") == f"delivery-{new}"
                or e["payload"].get("assignment_id") == new
            ),
        )
        delivery_event = need(delivered_event)
        sid = need(windows_session)
        need(public_ok)
        require(
            event.get("aggregate_type") == "execution_lease"
            and event.get("aggregate_id") == f"delivery-{new}"
            and event.get("actor_id") == leader
            and event.get("idempotency_key") == f"lease.released:{new}"
            and event["payload"] == dict(document, reason="pr_created", stopped_session=sid)
            and events.index(delivery_event) < events.index(event),
            "release_conflict",
        )

    step("lease_release_record", release)
    if "manifest_history" not in checks:
        checks["manifest_history"] = {"status": "unknown", "reason": "prerequisite_unverified"}
    return {
        "schema_version": "1.0",
        "observed_commit": revision,
        "event_count": len(events) if events is not None else None,
        "checks": checks,
        "manual_verification": [
            "current_session_state",
            "current_authority",
            "actual_test_results",
        ],
    }
