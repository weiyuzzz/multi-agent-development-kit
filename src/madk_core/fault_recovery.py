"""Fault detection and recovery advice, read-only and bounded.

Phase 1 only detects and recommends; it never retries, releases, or
rewrites branches by itself. A human or Leader confirms every action.
"""

import json
from datetime import UTC, datetime

from .heartbeat import freshness, unix_utc

DEFAULT_RETRY_LIMIT = 3
DEFAULT_STALE_AFTER_SECONDS = 300
MAX_ITEMS = 10


def _parse_time(value):
    if isinstance(value, (int, float)):
        return unix_utc(value)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return None


def detect_stale_sessions(sessions, now, stale_after=DEFAULT_STALE_AFTER_SECONDS):
    """Flag sessions whose heartbeat expired or vanished entirely."""
    findings = []
    for session in sessions[:MAX_ITEMS * 5]:
        if not isinstance(session, dict):
            continue
        sid = session.get("session_id")
        agent = session.get("agent_id")
        if not isinstance(sid, str) or not sid:
            continue
        beat = _parse_time(session.get("heartbeat_at"))
        if beat is None:
            findings.append({
                "session_id": sid, "agent_id": agent, "fault": "session_vanished",
                "advice": "No heartbeat on record; confirm stoppage before releasing the lease.",
            })
            continue
        state = freshness(beat, beat, now, stale_after)
        if state == "stale":
            age = int((now - beat).total_seconds())
            findings.append({
                "session_id": sid, "agent_id": agent, "fault": "heartbeat_stale",
                "age_seconds": age,
                "advice": "Heartbeat expired; probe the worker, then hand off or re-dispatch.",
            })
        elif state == "unknown":
            findings.append({
                "session_id": sid, "agent_id": agent, "fault": "heartbeat_unknown",
                "advice": "Heartbeat time invalid or in the future; verify clock and session state.",
            })
    return findings[:MAX_ITEMS]


def retry_advice(attempts, limit=DEFAULT_RETRY_LIMIT):
    """Bound automatic retries; escalate instead of looping forever."""
    if type(attempts) is not int or attempts < 0 or type(limit) is not int or limit < 1:
        return {"action": "escalate", "reason": "invalid attempt count"}
    if attempts < limit:
        return {"action": "retry", "attempt": attempts + 1, "limit": limit,
                "backoff_seconds": min(60 * 2 ** attempts, 900)}
    return {"action": "escalate", "attempts": attempts, "limit": limit,
            "reason": "retry limit reached; Leader ruling required"}


def branch_advice(behind_by, dirty=False):
    """Recommend branch refresh when behind main; never rewrite history."""
    if type(behind_by) is not int or behind_by < 0:
        return {"action": "unknown", "reason": "behind count unavailable"}
    if behind_by == 0:
        return {"action": "none", "reason": "branch is current"}
    if dirty:
        return {"action": "manual", "behind_by": behind_by,
                "reason": "working tree dirty; commit or stash before updating"}
    return {"action": "update_branch", "behind_by": behind_by,
            "reason": "merge main into the branch and rerun CI; do not rebase shared history"}


def assignment_faults(events, retry_limit=DEFAULT_RETRY_LIMIT):
    """Derive per-assignment faults from ownership events."""
    created, reported, attempts = {}, set(), {}
    for event in events:
        if not isinstance(event, dict):
            continue
        kind, key = event.get("event_type"), event.get("aggregate_id")
        if not isinstance(key, str):
            continue
        payload = event.get("payload") or {}
        if kind == "assignment.created":
            created[key] = payload
            issue = payload.get("issue_ref")
            if isinstance(issue, str):
                attempts[issue] = attempts.get(issue, 0) + 1
        elif kind in ("assignment.delivered", "assignment.handed_off"):
            reported.add(key)
    faults = []
    for key, payload in created.items():
        if key in reported:
            continue
        issue = payload.get("issue_ref")
        advice = retry_advice(attempts.get(issue, 1) - 1, retry_limit)
        faults.append({
            "assignment_id": key, "issue_ref": issue,
            "worker": payload.get("preferred_worker_agent_id"),
            "fault": "no_delivery_report", "retry": advice,
        })
    return faults[:MAX_ITEMS]


def fault_report(events, sessions=(), branches=(), now=None,
                 retry_limit=DEFAULT_RETRY_LIMIT,
                 stale_after=DEFAULT_STALE_AFTER_SECONDS):
    """One bounded anomaly summary for the Leader; read-only."""
    now = now or datetime.now(UTC)
    report = {
        "generated_at": now.isoformat(),
        "stale_sessions": detect_stale_sessions(list(sessions), now, stale_after),
        "assignment_faults": assignment_faults(events, retry_limit),
        "branch_advice": [
            {"branch": b.get("branch"), **branch_advice(b.get("behind_by"), bool(b.get("dirty")))}
            for b in list(branches)[:MAX_ITEMS] if isinstance(b, dict)
        ],
    }
    report["fault_count"] = (
        len(report["stale_sessions"]) + len(report["assignment_faults"])
        + sum(1 for b in report["branch_advice"] if b["action"] not in ("none", "unknown"))
    )
    return json.dumps(report, ensure_ascii=False, indent=2)


def run_fault_report(adapter, credential, sessions=(), branches=()):
    identity = adapter.check_identity(credential)
    if not identity.get("is_leader"):
        raise ValueError("fault-report requires the Leader identity")
    return fault_report(adapter.read_events(), sessions, branches)
