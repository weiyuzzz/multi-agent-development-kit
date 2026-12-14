import json
from datetime import UTC, datetime, timedelta

from madk_core.fault_recovery import (
    assignment_faults,
    branch_advice,
    detect_stale_sessions,
    fault_report,
    retry_advice,
)

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)


def test_stale_and_vanished_sessions():
    sessions = [
        {"session_id": "s1", "agent_id": "mac",
         "heartbeat_at": (NOW - timedelta(seconds=60)).isoformat()},
        {"session_id": "s2", "agent_id": "windows",
         "heartbeat_at": (NOW - timedelta(hours=2)).isoformat()},
        {"session_id": "s3", "agent_id": "cloud-codex-01"},
        {"session_id": "s4", "agent_id": "cloud-codex-02",
         "heartbeat_at": (NOW + timedelta(hours=1)).isoformat()},
    ]
    faults = detect_stale_sessions(sessions, NOW, stale_after=300)
    by_id = {f["session_id"]: f["fault"] for f in faults}
    assert by_id == {"s2": "heartbeat_stale", "s3": "session_vanished",
                     "s4": "heartbeat_unknown"}


def test_retry_limit_and_backoff():
    assert retry_advice(0)["action"] == "retry"
    assert retry_advice(2)["backoff_seconds"] == 240
    assert retry_advice(3)["action"] == "escalate"
    assert retry_advice(-1)["action"] == "escalate"


def test_branch_advice():
    assert branch_advice(0)["action"] == "none"
    assert branch_advice(5)["action"] == "update_branch"
    assert branch_advice(5, dirty=True)["action"] == "manual"
    assert branch_advice(None)["action"] == "unknown"


def _event(kind, key, issue="weiyuzzz/repo#1", worker="mac"):
    return {"event_type": kind, "aggregate_id": key,
            "payload": {"issue_ref": issue, "preferred_worker_agent_id": worker}}


def test_assignment_faults_skip_reported():
    events = [
        _event("assignment.created", "asg_1"),
        _event("assignment.delivered", "asg_1"),
        _event("assignment.created", "asg_2", issue="weiyuzzz/repo#2"),
    ]
    faults = assignment_faults(events)
    assert [f["assignment_id"] for f in faults] == ["asg_2"]
    assert faults[0]["retry"]["action"] == "retry"


def test_fault_report_bounded_and_counted():
    report = json.loads(fault_report(
        [_event("assignment.created", "asg_9")],
        sessions=[{"session_id": "sx", "agent_id": "mac"}],
        branches=[{"branch": "feature/x", "behind_by": 3}],
        now=NOW,
    ))
    assert report["fault_count"] == 3
    assert report["branch_advice"][0]["action"] == "update_branch"
