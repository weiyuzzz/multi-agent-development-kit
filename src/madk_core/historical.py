"""Replay owner cancellation on the trusted project event log, never on Issue comments."""

import re

from .planning import require, text

REASON = "owner_cancelled"
SHA = re.compile(r"[a-f0-9]{40}")
REPO = re.compile(r"[a-zA-Z0-9-]+/(?!\.{1,2}(?:#|$))[a-zA-Z0-9_.-]+")
FIELDS = {"assignment_id", "handoff_id", "issue_ref", "checkpoint_commit", "stopped_session",
          "pull_number", "evidence_comment_id", "cleanup_confirmed"}


def history(events, request):
    """Only a single legacy Active, registration and terminal partial handoff qualify."""
    key, sid, issue = (request[k] for k in ("assignment_id", "stopped_session", "issue_ref"))
    require(set(request) == FIELDS and request["cleanup_confirmed"] is True
            and all(type(request[k]) is int and request[k] > 0
                    for k in ("pull_number", "evidence_comment_id"))
            and all(text(x) for x in (key, sid, request["handoff_id"]))
            and SHA.fullmatch(request["checkpoint_commit"])
            and re.fullmatch(REPO.pattern + r"#[1-9][0-9]*", issue), "invalid cancellation")
    relevant = []
    for event in events:
        data = event["payload"]
        if (event["aggregate_id"] in (key, sid) or data.get("assignment_id") == key
                or data.get("from_session_id") == sid or data.get("session_id") == sid
                or data.get("handoff_id") == request["handoff_id"]
                or str(data.get("issue_ref", "")).casefold() == issue.casefold()):
            relevant.append(event)
    require(len(relevant) == 3, "ambiguous ownership or later activity")
    created, session, handoff = relevant
    spec, binding, report = (e["payload"] for e in relevant)
    worker = spec.get("preferred_worker_agent_id")
    issuer = created["actor_id"]
    expected = (
        ("assignment.created", "assignment", key, issuer, f"assignment:{key}:published"),
        ("session.registered", "session", sid, worker, f"session:{sid}:registered"),
        ("assignment.handed_off", "assignment", key, worker,
         "handoff:" + request["handoff_id"] + ":recorded"),
    )
    require(all((e["event_type"], e["aggregate_type"], e["aggregate_id"], e["actor_id"],
                 e["idempotency_key"]) == fields for e, fields in zip(relevant, expected))
            and len({e["project_id"] for e in relevant}) == 1
            and len({e["event_id"] for e in relevant}) == 3
            and text(issuer) and text(worker) and issuer != worker
            and spec.get("assignment_type") == "active" and "baseline" not in spec
            and spec["issue_ref"] == issue and text(spec["branch"])
            and binding["agent_id"] == worker and binding["session_id"] == sid
            and text(binding["account_id"])
            and report == dict(branch=spec["branch"], from_session_id=sid, issue_ref=issue,
                               handoff_id=request["handoff_id"],
                               checkpoint_commit=request["checkpoint_commit"]),
            "invalid legacy ownership chain")
    return created, session, handoff


def cancelled(events):
    """Recognize only a complete owner receipt. No explicit start can share its key."""
    result = set()
    for pos, e in enumerate(events):
        data = e["payload"]
        if e["event_type"] != "lease.released" or data.get("reason") != REASON:
            continue
        require(FIELDS <= data.keys(), "incomplete owner receipt")
        request = {k: data[k] for k in FIELDS}
        key = request["assignment_id"]
        created, session, handoff = history(events[:pos] + events[pos + 1:], request)
        owner = request["issue_ref"].split("/")[0]
        require(e["event_type"] == "lease.released" and e["aggregate_type"] == "execution_lease"
                and e["actor_id"] == "github-owner." + owner
                and e["aggregate_id"] == "cancel-" + key
                and e["idempotency_key"] == "lease.released:" + key
                and e["project_id"] == created["project_id"]
                and type(e["expected_revision"]) is int and e["expected_revision"] == pos and handoff in events[:pos]
                and set(data) == FIELDS | {"reason", "source_revision", "owner_id", "source_events", "evidence_sha256"}
                and type(data["owner_id"]) is int and data["owner_id"] > 0
                and SHA.fullmatch(data["source_revision"])
                and re.fullmatch(r"[0-9a-f]{64}", data["evidence_sha256"])
                and data["source_events"] == [v["event_id"] for v in (created, session, handoff)],
                "unverified owner cancellation")
        result.add(key)
    return result
