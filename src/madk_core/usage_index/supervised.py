"""Reconcile supervised assignments without manufacturing execution leases."""

import re
from collections import defaultdict

from ..decisions import _closed
from ..historical import cancelled
from ..errors import PolicyViolation


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _matched(history, sessions):
    if len(history) != 3:
        return False
    (_, created), (position, proof), (_, release) = history
    key = created["aggregate_id"]
    task = created["payload"]
    worker = task.get("preferred_worker_agent_id")
    leader = created["actor_id"]
    report = proof["payload"]
    sid = report.get("from_session_id")
    if not (
        created["event_type"] == "assignment.created"
        and created["aggregate_type"] == "assignment"
        and created["idempotency_key"] == f"assignment:{key}:published"
        and task.get("assignment_type") == "active"
        and _text(worker)
        and proof["actor_id"] == worker
        and proof["aggregate_type"] == "assignment"
        and all(_text(task.get(k)) and task[k] == report.get(k) for k in ("issue_ref", "branch"))
        and _text(sid)
        and len(sessions[sid]) == 1
        and _text(report.get("checkpoint_commit"))
        and re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", report["checkpoint_commit"])
        and release["event_type"] == "lease.released"
        and release["idempotency_key"] == f"lease.released:{key}"
        and release["payload"].get("assignment_id") == key
    ):
        return False
    registered, session = sessions[sid][0]
    binding = session["payload"]
    if not (
        registered < position
        and session["event_type"] == "session.registered"
        and session["actor_id"] == binding.get("agent_id") == worker
        and binding.get("session_id") == sid
        and _text(binding.get("account_id"))
    ):
        return False
    if proof["event_type"] == "assignment.handed_off":
        handoff = report.get("handoff_id")
        if not _text(handoff) or proof["idempotency_key"] != f"handoff:{handoff}:recorded":
            return False
    elif not (
        proof["event_type"] == "assignment.delivered"
        and proof["idempotency_key"] == f"assignment.delivered:{key}"
        and report.get("assignment_id") == key
        and _text(report.get("pr_url"))
        and _text(report.get("report_sha256"))
        and re.fullmatch(r"[0-9a-f]{64}", report["report_sha256"])
    ):
        return False
    # Reuse the Leader's exact release payload, actor, aggregate and stop checks.
    try:
        return _closed([created, proof, release], leader) == {key}
    except PolicyViolation:
        return False


def supervised_reviews(events):
    """Return pending assignment IDs and independently matched release event IDs."""
    managed = {
        e["aggregate_id"]
        for e in events
        if e["event_type"] == "assignment.created"
        and (
            "preferred_worker_agent_id" in e["payload"]
            or e["idempotency_key"] == f"assignment:{e['aggregate_id']}:published"
        )
    }
    if not managed:
        return set(), set()
    sessions = defaultdict(list)
    histories = defaultdict(list)
    for position, event in enumerate(events):
        key = event["aggregate_id"]
        if event["event_type"] == "lease.released":
            key = event["payload"].get("assignment_id")
        elif event["aggregate_type"] == "session":
            sessions[key].append((position, event))
            continue
        elif event["aggregate_type"] != "assignment":
            continue
        if _text(key) and key in managed:
            histories[key].append((position, event))
    terminal = cancelled(events)
    pending, matched = set(), set()
    for key in managed:
        history = histories[key]
        if key in terminal or _matched(history, sessions):
            matched.add(history[-1][1]["event_id"])
        else:
            pending.add(key)
    return pending, matched
