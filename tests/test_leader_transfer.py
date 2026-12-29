import json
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


def test_repair_reads_one_revision_and_rechecks_remote_comments(stopped, monkeypatch):
    from madk_core.device import GhClient
    from madk_core.errors import ConflictError
    from madk_core.github_snapshot import SnapshotClient

    adapter, args, _ = stopped
    approved = approve(stopped)

    def disconnected(*args, **kwargs):
        raise ConnectionError()

    with monkeypatch.context() as patch:
        patch.setattr(adapter, "_ensure_issue_comment", disconnected)
        with pytest.raises(ConnectionError):
            transfer(adapter, LEADER, args)
    args.apply = False
    remote = adapter.client
    repo = adapter.project_repository
    client = SnapshotClient(repo)
    reads = []
    requests = []

    def get(path, **kw):
        requests.append(path)
        if "/git/trees/" in path:
            return {
                "truncated": False,
                "tree": [
                    {"type": "blob", "mode": "100644", "path": name, "sha": blob.sha}
                    for (owner, name), blob in remote.files.items() if owner == repo
                ],
            }
        return remote.get_json(path, **kw)

    def contents(self, owner, path, *, ref=None):
        if path.startswith((".madk/assignments/", ".madk/handoffs/")):
            reads.append((ref, path))
        return remote.get_contents(owner, path, ref=ref)

    monkeypatch.setattr(client, "get_json", get)
    monkeypatch.setattr(GhClient, "get_contents", contents)
    monkeypatch.setattr(adapter, "client", client)
    preview = transfer(adapter, LEADER, args)
    assert preview["status"] == "repair" and preview["assignment_id"] == approved["assignment_id"]
    expected = {
        f".madk/assignments/{preview['previous']}.json",
        f".madk/assignments/{preview['assignment_id']}.json",
        f".madk/handoffs/{preview['handoff_id']}.json",
    }
    assert len(reads) == 3 and set(reads) == {(preview["revision"], path) for path in expected}
    reads.clear()
    requests.clear()
    assert transfer(adapter, LEADER, args) == preview
    assert not reads
    assert any(path.endswith("/commits/HEAD") for path in requests)
    assert any(path.endswith("/comments") for path in requests)
    remote.comments.append(dict(remote.comments[0], id=9999))
    with pytest.raises(ConflictError, match="Duplicate equivalent"):
        transfer(adapter, LEADER, args)
    remote.comments.pop()

    # A later control commit can change a previously cached report.
    report = f".madk/handoffs/{preview['handoff_id']}.json"
    blob = remote.files[repo, report]
    changed = dict(json.loads(blob.content), remaining=["Different instructions"])
    remote.put_contents(repo, report, json.dumps(changed), message="drift", sha=blob.sha)
    with pytest.raises(ConflictError, match="Conflicting MADK marker"):
        transfer(adapter, LEADER, args)
    assert reads == [(f"{remote.put_count:040x}", report)]


def test_transfer_stops_if_control_moves_during_report_read(stopped, monkeypatch):
    adapter, args, _ = stopped
    approve(stopped)
    remote = adapter.client
    before = adapter.read_events()
    get = remote.get_contents

    def moved(repo, path, *, ref=None):
        result = get(repo, path, ref=ref)
        if path.startswith(".madk/handoffs/"):
            remote.put_count += 1
        return result

    monkeypatch.setattr(remote, "get_contents", moved)
    with pytest.raises(PolicyViolation, match="project changed during transfer"):
        transfer(adapter, LEADER, args)
    assert adapter.read_events() == before
