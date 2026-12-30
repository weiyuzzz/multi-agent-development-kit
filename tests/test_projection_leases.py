"""A supervised receipt cannot release a separately started execution lease."""

from copy import deepcopy

import pytest
from test_github_adapter import (
    LEADER_CREDENTIAL,
    PROJECT_REPOSITORY,
    WORKER_CREDENTIAL,
    FakeGitHubClient,
    handoff_report,
)
from test_overview_github import PACKET, Reads

from madk_core.decisions import _closed
from madk_core.errors import PolicyViolation
from madk_core.github_adapter import GitHubProjectAdapter
from madk_core.leader_status import _ownership
from madk_core.models import acceptance_checklist
from madk_core.overview.github import github_snapshot
from madk_core.overview.trace import trace

SID = "session-worker-a"
KEY = PACKET["assignment_id"]


def history(mode):
    adapter = GitHubProjectAdapter(FakeGitHubClient(), PROJECT_REPOSITORY)
    packet = dict(PACKET, assignment_type=mode, reserved_continuation_authorized=mode == "reserved")
    adapter.publish_assignment(packet, actor_credential=LEADER_CREDENTIAL)
    adapter.register_session(SID, actor_credential=WORKER_CREDENTIAL)
    return adapter


def started(created, lease="lease-one"):
    return dict(
        created,
        event_type="assignment.started",
        actor_id="worker-a",
        event_id="start",
        idempotency_key="start",
        payload={"session_id": SID, "lease_id": lease},
    )


def snapshot(adapter, events, monkeypatch):
    monkeypatch.setattr(GitHubProjectAdapter, "read_events", lambda _: events)
    return github_snapshot(Reads(adapter.client), PROJECT_REPOSITORY)


def ownership(adapter, events):
    return _ownership(events, "project-a", "leader-a", adapter.load_agents_registry(), 20)


@pytest.mark.parametrize("actor", ["worker-a", "leader-a"])
def test_started_reservation_uses_registered_session(actor, monkeypatch):
    adapter = history("reserved")
    events = adapter.read_events()
    before = snapshot(adapter, events, monkeypatch)["assignments"][0]
    assert before["status"] == "reserved" and before["session_id"] is None
    assert before["lease_status"] == "unknown"
    events.append(dict(started(events[0]), actor_id=actor))
    original = deepcopy(events)
    data = snapshot(adapter, events, monkeypatch)
    (row,) = data["assignments"]
    assert row["status"] == "active" and row["lease_status"] == "held"
    assert row["evidence"]["lease_id"] == "lease-one"
    assert trace(data, PROJECT_REPOSITORY)["rows"][0]["session_id"] == SID
    assert ownership(adapter, events)["workers"]["items"][0]["counts"] == {"active": 1}
    assert events == original and events[0]["payload"]["assignment_type"] == "reserved"


@pytest.mark.parametrize(
    "problem", ["actor", "duplicate", "ended", "worker", "cancelled", "missing", "assignment"]
)
def test_inconsistent_reservation_never_becomes_active(problem, monkeypatch):
    adapter = history("reserved")
    events = adapter.read_events()
    start = started(events[0])
    if problem == "actor":
        start["actor_id"] = "worker-b"
    elif problem == "missing":
        start["payload"]["session_id"] = "unregistered"
    elif problem == "assignment":
        start["payload"]["assignment_id"] = "other"
    elif problem == "duplicate":
        events.append(started(events[0], "another"))
    elif problem == "ended":
        events.append(
            dict(events[1], event_type="session.status_changed", payload={"status": "ended"})
        )
    elif problem == "worker":
        events[1]["actor_id"] = events[1]["payload"]["agent_id"] = "worker-b"
    elif problem == "cancelled":
        events.append(dict(events[0], event_type="assignment.cancelled"))
    events.append(start)
    with pytest.raises(ValueError):
        snapshot(adapter, events, monkeypatch)


def released(adapter, mode):
    if mode == "handoff":
        h = dict(handoff_report(), acceptance_checklist=acceptance_checklist(PACKET))
        adapter.publish_handoff(h, actor_credential=WORKER_CREDENTIAL)
        adapter.release_handoff(
            h["handoff_id"],
            actor_credential=LEADER_CREDENTIAL,
            stopped_session=SID,
            checkpoint=h["checkpoint_commit"],
        )
        return adapter.read_events()
    events = adapter.read_events()
    payload = {
        "assignment_id": KEY,
        "from_session_id": SID,
        "issue_ref": PACKET["issue_ref"],
        "branch": PACKET["branch"],
        "checkpoint_commit": "b" * 40,
    }
    events.extend(
        [
            dict(
                events[0],
                event_id="proof",
                event_type="assignment.delivered",
                actor_id="worker-a",
                idempotency_key="assignment.delivered:" + KEY,
                payload=payload,
            ),
            dict(
                events[0],
                event_id="release",
                event_type="lease.released",
                aggregate_type="execution_lease",
                aggregate_id="delivery-" + KEY,
                idempotency_key="lease.released:" + KEY,
                payload=dict(payload, reason="pr_created", stopped_session=SID),
            ),
        ]
    )
    return events


@pytest.mark.parametrize("mode", ["delivery", "handoff"])
@pytest.mark.parametrize("case", ["distinct", "collision", "late"])
def test_conflicting_receipt_blocks_every_reader(mode, case, monkeypatch):
    adapter = history("active")
    events = released(adapter, mode)
    assert _closed(events, "leader-a") == {KEY}
    assert not ownership(adapter, events)["workers"]["items"][0]["counts"]
    assert snapshot(adapter, events, monkeypatch)["assignments"][0]["lease_status"] == "released"
    lease = events[-1]["aggregate_id"] if case == "collision" else "lease-one"
    events.insert(len(events) if case == "late" else 2, started(events[0], lease))
    with pytest.raises(PolicyViolation, match="explicit lease"):
        _closed(events, "leader-a")
    with pytest.raises(PolicyViolation, match="explicit lease"):
        ownership(adapter, events)
    with pytest.raises(PolicyViolation, match="explicit lease"):
        snapshot(adapter, events, monkeypatch)


def test_explicit_delivery_release_requires_its_own_lease(monkeypatch):
    adapter = history("active")
    events = released(adapter, "delivery")
    events.insert(2, started(events[0]))
    events[-1].update(aggregate_id="lease-one", idempotency_key="release-one")
    (row,) = snapshot(adapter, events, monkeypatch)["assignments"]
    assert row["lease_status"] == "released" and row["status"] == "in_review"
    events[-1]["aggregate_id"] = "other"
    with pytest.raises(ValueError):
        snapshot(adapter, events, monkeypatch)


def test_receipt_marker_alone_does_not_release_explicit_lease(monkeypatch):
    adapter = history("active")
    events = released(adapter, "delivery")
    events.insert(2, started(events[0]))
    events[-1]["aggregate_id"] = "lease-one"
    with pytest.raises(PolicyViolation, match="explicit lease"):
        snapshot(adapter, events, monkeypatch)


def test_unrelated_start_does_not_block_supervised_release():
    events = released(history("active"), "handoff")
    other = dict(events[0], aggregate_id="unrelated", event_id="other")
    events.extend([other, started(other)])
    assert _closed(events, "leader-a") == {KEY}
