"""Offline Leader and Worker round trips across mixed transfer and rework attempts."""

import json
from copy import deepcopy

import pytest
from test_goal_lifecycle import server as server_fixture
from test_leader_transfer import (
    LEADER,
    SHA,
    WORKER,
    WORKER_B_CREDENTIAL,
    A,
    approve,
    handoff_report,
    host,
    submit,
    transfer,
)
from test_leader_transfer import managed as managed_fixture
from test_leader_transfer import stopped as stopped_fixture

from madk_core.auto_review import _prior_feedback
from madk_core.codex_session.goals import worker_goal
from madk_core.delivery import predecessor
from madk_core.errors import ConflictError, PolicyViolation
from madk_core.lifecycle import revision_source
from madk_core.models import acceptance_checklist
from madk_core.worker_host.claim import _candidate

managed = managed_fixture
stopped = stopped_fixture
server = server_fixture


@pytest.fixture
def rejected(stopped):
    adapter, args, original = stopped
    approve(stopped)
    key = transfer(adapter, LEADER, args)["assignment_id"]
    packet = adapter.get_assignment_packet(A, key)
    submit(adapter, packet, "session-next", WORKER_B_CREDENTIAL)
    args.assignment_id, args.checkpoint, args.spent = key, SHA, 3
    args.feedback = "Fix the missing validation"
    args.decision = [["AC-0", "rejected", "ci", "regression"]]
    with pytest.raises(PolicyViolation, match="release"):
        host.decide(adapter, LEADER, args)
    adapter.release_delivery(
        key, actor_credential=LEADER, stopped_session="session-next", checkpoint=SHA
    )
    assert host.decide(adapter, LEADER, args)["status"] == "rework"
    assert "[ ] **AC-0**" in (args.planning / "REQUIREMENTS.md").read_text()
    args.action = "cycle"
    return adapter, args, original


@pytest.mark.parametrize(
    "method", ["_append_event", "_write_immutable_json", "_ensure_issue_comment"]
)
def test_rework_after_transfer_recovers_once_and_completes(rejected, monkeypatch, method):
    adapter, args, original = rejected
    args.apply = False
    draft = host.cycle(adapter, LEADER, args)["packet"]
    key = draft["assignment_id"]
    assert key not in {original["assignment_id"], args.assignment_id}
    assert draft["rework_of"] == args.assignment_id
    assert draft["branch"] != original["branch"]
    assert not any(item["passes"] for item in acceptance_checklist(draft))
    args.apply = True
    write = getattr(adapter, method)

    def lost(*pos, **kw):
        write(*pos, **kw)
        raise ConnectionError("lost acknowledgement")

    with monkeypatch.context() as patch:
        patch.setattr(adapter, method, lost)
        with pytest.raises(ConnectionError):
            host.cycle(adapter, LEADER, args)
    host.cycle(adapter, LEADER, args)
    assert not host.cycle(adapter, LEADER, args)["published"]
    identity = adapter.check_identity(WORKER_B_CREDENTIAL, "worker-b")
    status, packet, events = _candidate(adapter, identity)
    assert status == "would_claim" and packet == draft
    assert sum(e["aggregate_id"] == key for e in events) == 1
    assert len(adapter.client.refs) == 3
    submit(adapter, packet, "session-fixed", WORKER_B_CREDENTIAL)
    adapter.release_delivery(
        key, actor_credential=LEADER, stopped_session="session-fixed", checkpoint=SHA
    )
    adapter.client.pr.update(state="closed", merged_at="now", merged=True)
    args.assignment_id, args.feedback = key, ""
    args.decision = [["AC-0", "accepted", "ci", "fixed"]]
    assert host.decide(adapter, LEADER, args)["status"] == "accepted"
    assert "[x] **AC-0**" in (args.planning / "REQUIREMENTS.md").read_text()


def test_mixed_history_rejects_changed_links(rejected):
    adapter, args, _ = rejected
    host.cycle(adapter, LEADER, args)
    chain = [e for e in adapter.read_events() if e["aggregate_type"] == "assignment"]
    assert predecessor(chain[:-1], chain[-1]) is None
    for index, field, value in [
        (1, "checkpoint_commit", "short"),
        (2, "branch", "elsewhere"),
        (2, "baseline", "elsewhere"),
        (2, "rework_of", chain[0]["aggregate_id"]),
        (3, "branch", "elsewhere"),
        (4, "branch", chain[0]["payload"]["branch"]),
        (4, "rework_of", chain[0]["aggregate_id"]),
        (4, "baseline", "different"),
        (4, "delivery_repository", "other/project"),
    ]:
        bad = deepcopy(chain)
        bad[index]["payload"][field] = value
        with pytest.raises(ConflictError):
            predecessor(bad[:-1], bad[-1])


def test_handoff_during_rework_keeps_feedback_without_restoring_old_files(
    rejected, server, tmp_path
):
    adapter, args, _ = rejected
    key = host.cycle(adapter, LEADER, args)["assignment_id"]
    packet = adapter.get_assignment_packet(A, key)
    report = dict(
        handoff_report(),
        handoff_id="handoff_222222222222",
        assignment_id=key,
        from_session_id="session-fixing",
        branch=packet["branch"],
        acceptance_checklist=acceptance_checklist(packet, ["ac-1"]),
    )
    adapter.client.branch_name = packet["branch"]
    adapter.register_session(report["from_session_id"], actor_credential=WORKER_B_CREDENTIAL)
    adapter.publish_handoff(report, actor_credential=WORKER_B_CREDENTIAL)
    args.to_worker = "worker-a"
    args.action, args.apply, args.handoff_id = "transfer", False, report["handoff_id"]
    preview = approve((adapter, args, report))
    assert preview["previous"] == key
    assert not any(item["passes"] for item in preview["checklist"])
    result = transfer(adapter, LEADER, args)
    new = adapter.get_assignment_packet(A, result["assignment_id"])
    assert new["branch"] == packet["branch"] and "rework_of" not in new
    cfg = adapter.load_project_config()
    assert revision_source(cfg, new) == args.assignment_id
    assert revision_source(cfg, adapter.get_assignment_packet(A, args.assignment_id)) is None
    wrong = deepcopy(cfg)
    wrong["policies"]["outcome_control"]["batches"][0]["issue"] = "other/repo#1"
    with pytest.raises(PolicyViolation, match="inconsistent rework"):
        revision_source(wrong, new)
    missing = deepcopy(cfg)
    missing["policies"]["lifecycle"]["feedback"].clear()
    with pytest.raises(PolicyViolation, match="inconsistent rework"):
        revision_source(missing, new)
    server.reply = '{"files":[{"path":"src/api.py","content":"pass"}]}'
    worker_goal(
        tmp_path, tmp_path, new, adapter.load_project_config(), 60, lambda: None, handoff=report
    )
    review = tmp_path / (args.assignment_id + ".json")
    record = {
        "assignment_id": args.assignment_id,
        "issue_ref": A,
        "passed": False,
        "feedback": args.feedback,
    }
    review.write_text(json.dumps(record))
    path = tmp_path / (new["assignment_id"] + ".json")
    assert _prior_feedback(cfg, new, path) == args.feedback
    review.write_text(json.dumps(dict(record, feedback="obsolete")))
    with pytest.raises(PolicyViolation, match="feedback changed"):
        _prior_feedback(cfg, new, path)
    assert args.feedback in server.objective
    assert report["remaining"][0] in server.objective
    submit(adapter, new, "session-new", WORKER)
    adapter.release_delivery(
        new["assignment_id"], actor_credential=LEADER, stopped_session="session-new", checkpoint=SHA
    )
    adapter.client.pr.update(state="closed", merged_at="now", merged=True)
    args.assignment_id, args.feedback = new["assignment_id"], ""
    args.decision = [["AC-0", "accepted", "ci", "verified-again"]]
    assert host.decide(adapter, LEADER, args)["status"] == "accepted"
    assert "[x] **AC-0**" in (args.planning / "REQUIREMENTS.md").read_text()
