"""Offline negative controls for the #203 receipt comparison."""

from pathlib import Path
from runpy import run_path

import pytest

verify = run_path(str(Path(__file__).parents[1] / "docs/e2e-acceptance/real_drill.py"))["verify"]


@pytest.fixture
def evidence():
    checkpoint = "a" * 40
    task = {"worker": "w", "assignment_id": "a", "issue_ref": "demo/work#3"}
    claim = {
        **task,
        "project_id": "p",
        "status": "awaiting_confirmation",
        "dry_run": False,
        "execution_authorized": False,
        "executed": False,
        "human_confirmation_required": True,
    }
    base = {
        **task,
        "local_session": "s",
        "dry_run": False,
        "execution_authorized": False,
        "lease_released": False,
        "context_bytes": 500,
    }
    session = [
        dict(base, status="heartbeat", sequence=1),
        dict(base, status="stopped", heartbeats=1),
    ]
    event = {**task, "event_type": "assignment.handed_off", "checkpoint_commit": checkpoint}
    poll = {
        "project_id": "p",
        "role": "leader",
        "execution_authorized": False,
        "truncated": 0,
        "notifications": [dict(event, handoff_id="h", branch="test")],
    }
    review = {
        "project_id": "p",
        "truncated": 0,
        "auto_merge": False,
        "reviews": [
            dict(
                event,
                recommendation="hold",
                reasons=["no_pr_url"],
                human_confirmation_required=True,
            )
        ],
    }
    return claim, session, poll, review, checkpoint


def test_matched_hold(evidence):
    verify(*evidence)


@pytest.mark.parametrize(
    "fault",
    [
        "preview",
        "gap",
        "unknown",
        "different_session",
        "oversize",
        "worker",
        "duplicate",
        "truncated",
        "head",
        "merge",
        "gate",
    ],
)
def test_refuse_incomplete_chain(evidence, fault):
    claim, session, poll, review, _ = evidence
    changes = {
        "preview": (claim, "dry_run", True),
        "gap": (session[0], "sequence", 2),
        "unknown": (session[1], "status", "unknown"),
        "different_session": (session[0], "local_session", "other"),
        "oversize": (session[1], "context_bytes", 6001),
        "worker": (poll, "role", "worker"),
        "duplicate": (poll, "notifications", poll["notifications"] * 2),
        "truncated": (review, "truncated", 1),
        "head": (review["reviews"][0], "checkpoint_commit", "b" * 40),
        "merge": (review["reviews"][0], "recommendation", "merge"),
        "gate": (review["reviews"][0], "human_confirmation_required", False),
    }
    obj, key, value = changes[fault]
    obj[key] = value
    with pytest.raises(ValueError):
        verify(*evidence)
