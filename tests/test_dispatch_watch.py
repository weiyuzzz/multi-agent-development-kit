"""Role isolation, restart and failure semantics of the foreground event poller."""

import json
from copy import deepcopy

import pytest
import test_delivery
from test_github_adapter import (
    ISSUE_REF,
    LEADER_CREDENTIAL,
    PROJECT_REPOSITORY,
    WORKER_B_CREDENTIAL,
    WORKER_CREDENTIAL,
    FakeGitHubClient,
    assignment_packet,
    handoff_report,
)

from madk_core import dispatch_watch
from madk_core.cli import main
from madk_core.errors import PolicyViolation
from madk_core.github_adapter import GitHubProjectAdapter

project = test_delivery.project


class Client(FakeGitHubClient):
    def get_json(self, path, *, params=None):
        if path == f"/repos/{PROJECT_REPOSITORY}/commits/HEAD":
            return {"sha": "a" * 40}
        return super().get_json(path, params=params)


@pytest.fixture
def adapter():
    return GitHubProjectAdapter(Client(), PROJECT_REPOSITORY)


def poll(adapter, cache, credential=WORKER_CREDENTIAL):
    before = (
        deepcopy(adapter.client.files),
        deepcopy(adapter.client.comments),
        adapter.client.put_count,
    )
    output = []
    dispatch_watch.poll_once(adapter, credential, cache, output.append)
    assert before == (adapter.client.files, adapter.client.comments, adapter.client.put_count)
    assert len(output) == 1
    assert output[0]["execution_authorized"] is False
    return output[0]


def test_worker_leader_restart_and_handoff(adapter, tmp_path):
    assert poll(adapter, tmp_path)["notifications"] == []
    packet = assignment_packet()
    adapter.publish_assignment(packet, actor_credential=LEADER_CREDENTIAL)
    assigned = poll(adapter, tmp_path)
    assert not assigned["initial"]
    assert assigned["notifications"] == [
        {
            "event_type": "assignment.created",
            "assignment_id": packet["assignment_id"],
            "issue_ref": ISSUE_REF,
            "assignment_type": "active",
        }
    ]
    assert poll(adapter, tmp_path, WORKER_B_CREDENTIAL)["notifications"] == []
    assert poll(adapter, tmp_path, LEADER_CREDENTIAL)["notifications"] == []
    assert poll(adapter, tmp_path)["notifications"] == []
    adapter.register_session("session-worker-a", actor_credential=WORKER_CREDENTIAL)
    adapter.publish_handoff(handoff_report(), actor_credential=WORKER_CREDENTIAL)
    reviewed = poll(adapter, tmp_path, LEADER_CREDENTIAL)
    assert reviewed["role"] == "leader"
    assert reviewed["notifications"] == [
        {
            "event_type": "assignment.handed_off",
            "assignment_id": packet["assignment_id"],
            "issue_ref": ISSUE_REF,
            "worker": "worker-a",
            "checkpoint_commit": handoff_report()["checkpoint_commit"],
            "handoff_id": handoff_report()["handoff_id"],
            "branch": handoff_report()["branch"],
        }
    ]
    assert poll(adapter, tmp_path, LEADER_CREDENTIAL)["notifications"] == []
    assert poll(adapter, tmp_path / "fresh")["notifications"] == []
    raw = (tmp_path / "dispatch-v1.sqlite3").read_bytes()
    for value in (WORKER_CREDENTIAL, LEADER_CREDENTIAL, ISSUE_REF, packet["assignment_id"]):
        assert value.encode() not in raw


def test_failed_output_and_history_rewrite(adapter, tmp_path, monkeypatch):
    adapter.publish_assignment(assignment_packet(), actor_credential=LEADER_CREDENTIAL)

    def broken(_):
        raise OSError

    with pytest.raises(OSError):
        dispatch_watch.poll_once(adapter, WORKER_CREDENTIAL, tmp_path, broken)
    result = poll(adapter, tmp_path)
    assert result["initial"] and len(result["notifications"]) == 1
    events = adapter.read_events()
    original = deepcopy(events)
    monkeypatch.setattr(GitHubProjectAdapter, "read_events", lambda _: events)
    events[0]["payload"]["points"] += 1
    with pytest.raises(PolicyViolation, match="history"):
        poll(adapter, tmp_path)
    events.clear()
    with pytest.raises(PolicyViolation, match="history"):
        poll(adapter, tmp_path)
    events.extend(original)
    assert poll(adapter, tmp_path)["notifications"] == []


def test_delivery_after_cursor_and_rejected_events(adapter, tmp_path, monkeypatch):
    adapter.publish_assignment(assignment_packet(), actor_credential=LEADER_CREDENTIAL)
    events = adapter.read_events()
    monkeypatch.setattr(GitHubProjectAdapter, "read_events", lambda _: events)
    assert not poll(adapter, tmp_path, LEADER_CREDENTIAL)["notifications"]
    report = dict(
        events[0],
        event_id="evt_report",
        event_type="assignment.delivered",
        actor_id="worker-a",
        payload={"issue_ref": ISSUE_REF, "notes": "sensitive"},
    )
    events.append(report)
    for bad in (
        {"actor_id": "worker-b"},
        {"project_id": "wrong"},
        {"event_id": events[0]["event_id"]},
    ):
        events[-1] = report | bad
        with pytest.raises(PolicyViolation):
            poll(adapter, tmp_path, LEADER_CREDENTIAL)
    events[-1] = report
    result = poll(adapter, tmp_path, LEADER_CREDENTIAL)
    assert result["notifications"][0]["event_type"] == "assignment.delivered"
    assert "sensitive" not in json.dumps(result)


def test_cli_rounds_and_redaction(adapter, tmp_path, monkeypatch, capsys):
    packet = assignment_packet()
    packet.update(assignment_type="reserved", reserved_continuation_authorized=True)
    waits = []

    def wait(seconds):
        waits.append(seconds)
        adapter.publish_assignment(packet, actor_credential=LEADER_CREDENTIAL)

    monkeypatch.setattr(dispatch_watch.time, "sleep", wait)
    monkeypatch.setattr("madk_core.github_cli.GitHubClient", lambda *a, **kw: adapter.client)
    monkeypatch.setenv("GITHUB_TOKEN", "unused")
    monkeypatch.setenv("MADK_AGENT_CREDENTIAL", WORKER_CREDENTIAL)
    args = [
        "github",
        "poll",
        "--project-repository",
        PROJECT_REPOSITORY,
        "--cache-dir",
        str(tmp_path),
        "--rounds",
        "2",
    ]
    assert main(args) == 0
    assert waits == [120]
    first, second = map(json.loads, capsys.readouterr().out.splitlines())
    assert first["initial"] and not first["notifications"]
    assert second["notifications"][0]["assignment_type"] == "reserved"
    assert not second["execution_authorized"]
    assert main([*args, "--interval", "0"]) == 2
    monkeypatch.setenv("MADK_AGENT_CREDENTIAL", "invalid")
    assert main(args) == 2
    captured = capsys.readouterr()
    assert not captured.out and "Poll failed" in captured.err and "invalid" not in captured.err


def test_real_delivery_adapter(project, tmp_path, monkeypatch):
    adapter, _ = project
    original = adapter.client.get_json

    def read(path, **kwargs):
        if path == f"/repos/{PROJECT_REPOSITORY}/commits/HEAD":
            return {"sha": "c" * 40}
        return original(path, **kwargs)

    monkeypatch.setattr(adapter.client, "get_json", read)
    assert not poll(adapter, tmp_path, LEADER_CREDENTIAL)["notifications"]
    test_delivery.publish(project)
    result = poll(adapter, tmp_path, LEADER_CREDENTIAL)
    assert result["prompt"]
    assert result["notifications"] == [
        {
            "event_type": "assignment.delivered",
            "worker": "worker-a",
            "issue_ref": ISSUE_REF,
            "assignment_id": assignment_packet()["assignment_id"],
            "checkpoint_commit": test_delivery.CHECKPOINT_SHA,
            "pr_url": test_delivery.URL,
        }
    ]
    assert not poll(adapter, tmp_path, LEADER_CREDENTIAL)["notifications"]
    assert not poll(adapter, tmp_path)["notifications"]
    assert not any(e["event_type"] == "lease.released" for e in adapter.read_events())


def test_identity_changes_before_output(adapter, tmp_path, monkeypatch):
    adapter.publish_assignment(assignment_packet(), actor_credential=LEADER_CREDENTIAL)
    monkeypatch.setattr(adapter, "check_identity", lambda *_: {})
    with pytest.raises(PolicyViolation, match="Identity changed"):
        poll(adapter, tmp_path)
    assert not list(tmp_path.iterdir())


def test_limit_bounds_output_and_cursor_still_advances(adapter, tmp_path, monkeypatch):
    adapter.publish_assignment(assignment_packet(), actor_credential=LEADER_CREDENTIAL)
    events = adapter.read_events()
    monkeypatch.setattr(GitHubProjectAdapter, "read_events", lambda _: events)
    for i in range(3):
        events.append(
            dict(
                events[0],
                event_id=f"evt_report_{i}",
                event_type="assignment.handed_off",
                actor_id="worker-a",
                payload={
                    "issue_ref": ISSUE_REF,
                    "checkpoint_commit": "b" * 40,
                    "handoff_id": f"handoff_{i}",
                    "branch": "feat/x",
                    "notes": "sensitive",
                },
            )
        )
    output = []
    dispatch_watch.poll_once(adapter, LEADER_CREDENTIAL, tmp_path, output.append, limit=2)
    assert len(output[0]["notifications"]) == 2
    assert output[0]["truncated"] == 1
    assert "sensitive" not in json.dumps(output)
    assert poll(adapter, tmp_path, LEADER_CREDENTIAL)["notifications"] == []
    with pytest.raises(PolicyViolation, match="limit"):
        dispatch_watch.poll_once(adapter, LEADER_CREDENTIAL, tmp_path, output.append, limit=0)
