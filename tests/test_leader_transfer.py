import time

import pytest
from test_goal_lifecycle import (
    LEADER,
    SHA,
    WORKER,
    WORKER_B_CREDENTIAL,
    A,
    handoff_report,
    host,
    install,
    submit,
)
from test_goal_lifecycle import managed as managed_fixture

from madk_core.errors import PolicyViolation
from madk_core.leader_transfer import transfer, verify_review_packet
from madk_core.models import acceptance_checklist

managed = managed_fixture


@pytest.fixture
def stopped(managed):
    adapter, args = managed
    config = adapter.load_project_config()
    config["policies"]["dispatch"]["outcomes"][A]["split"] = {
        "reason": "handoff",
        "impact": "device unavailable",
    }
    install(adapter.client, config)
    first = host.cycle(adapter, LEADER, args)
    packet = adapter.get_assignment_packet(A, first["assignment_id"])
    assert first["worker"] == "worker-a"
    report = dict(
        handoff_report(),
        assignment_id=packet["assignment_id"],
        branch=packet["branch"],
        acceptance_checklist=acceptance_checklist(packet, ["ac-1"]),
    )
    adapter.client.branch_name = packet["branch"]
    adapter.register_session(report["from_session_id"], actor_credential=WORKER)
    adapter.publish_handoff(report, actor_credential=WORKER)
    args.action = "transfer"
    args.apply = False
    args.handoff_id = report["handoff_id"]
    args.to_worker = "worker-b"
    args.approve_transfer = None
    args.expires = int(time.time()) + 240
    return adapter, args, report


def approve(stopped):
    adapter, args, report = stopped
    adapter.release_handoff(
        args.handoff_id,
        stopped_session=report["from_session_id"],
        checkpoint=SHA,
        actor_credential=LEADER,
    )
    result = transfer(adapter, LEADER, args)
    assert result["status"] == "preview" and result["released"]
    args.approve_transfer = result["approval"]
    args.apply = True
    return result


def test_separate_stop_and_fresh_acceptance(stopped):
    adapter, args, report = stopped
    before = adapter.read_events()
    result = transfer(adapter, LEADER, args)
    assert result["status"] == "awaiting_stop_confirmation" and "approval" not in result
    assert result["completed"] == report["completed"]
    assert result["tests_run"] == report["tests_run"]
    args.apply = True
    with pytest.raises(PolicyViolation, match="independent release"):
        transfer(adapter, LEADER, args)
    assert adapter.read_events() == before
    args.apply = False
    preview = approve(stopped)
    assert preview["previous_checklist"][0]["passes"] and not preview["checklist"][0]["passes"]
    final = transfer(adapter, LEADER, args)
    assert final["published"] and not final["execution_authorized"]
    key = final["assignment_id"]
    assert key == preview["assignment_id"] != report["assignment_id"]
    adapter.register_session("session-next", actor_credential=WORKER_B_CREDENTIAL)
    checked = adapter.verify_transfer(
        A, key, args.handoff_id, "session-next", actor_credential=WORKER_B_CREDENTIAL
    )
    assert checked["report"] == report
    verify_review_packet(adapter.load_project_config(), adapter.read_events(), checked["packet"])
    with pytest.raises(PolicyViolation, match="review packet changed"):
        verify_review_packet(
            adapter.load_project_config(),
            adapter.read_events(),
            dict(checked["packet"], scope=["drift.py"]),
        )
    submit(adapter, checked["packet"], "session-next", WORKER_B_CREDENTIAL)
    args.assignment_id, args.checkpoint, args.spent = key, SHA, 3
    args.feedback = ""
    args.decision = [["AC-0", "accepted", "ci", "verified-after-transfer"]]
    with pytest.raises(PolicyViolation, match="release"):
        host.decide(adapter, LEADER, args)
    adapter.release_delivery(
        key, actor_credential=LEADER, stopped_session="session-next", checkpoint=SHA
    )
    adapter.client.pr.update(state="closed", merged_at="now", merged=True)
    assert host.decide(adapter, LEADER, args)["status"] == "accepted"
    assert "[x] **AC-0**" in (args.planning / "REQUIREMENTS.md").read_text()


@pytest.mark.parametrize(
    "method", ["_append_event", "_write_immutable_json", "_ensure_issue_comment"]
)
def test_lost_ack(stopped, monkeypatch, method):
    adapter, args, _ = stopped
    preview = approve(stopped)
    real = getattr(adapter, method)

    def lost(*pos, **kw):
        real(*pos, **kw)
        raise ConnectionError()

    monkeypatch.setattr(adapter, method, lost)
    with pytest.raises(ConnectionError):
        transfer(adapter, LEADER, args)
    monkeypatch.setattr(adapter, method, real)
    result = transfer(adapter, LEADER, args)
    assert result["published"] and result["assignment_id"] == preview["assignment_id"]
    before = adapter.read_events()
    assert transfer(adapter, LEADER, args) == result
    assert len([e for e in before if e["aggregate_id"] == result["assignment_id"]]) == 1
    assert adapter.read_events() == before


@pytest.mark.parametrize(
    "change", ["offline", "quota", "paused", "tip", "worker", "expiry", "confirmation"]
)
def test_changed_authority(stopped, monkeypatch, change):
    adapter, args, _ = stopped
    approve(stopped)
    before = adapter.read_events()
    if change == "offline":
        monkeypatch.setattr(host, "observation", lambda *a: None)
    elif change == "quota":
        monkeypatch.setattr(host, "_attach_quota_snapshot", lambda *a: None)
    elif change == "paused":
        config = adapter.load_project_config()
        config["policies"]["dispatch"]["paused"] = True
        install(adapter.client, config)
    elif change == "tip":
        monkeypatch.setattr(
            adapter, "_verify_checkpoint_branch_ancestry", lambda *a: ("f" * 40, "behind")
        )
    elif change == "worker":
        args.to_worker = "worker-a"
    elif change == "expiry":
        args.expires = int(time.time())
    else:
        args.approve_transfer = "invalid"
    with pytest.raises(PolicyViolation):
        transfer(adapter, LEADER, args)
    assert adapter.read_events() == before
