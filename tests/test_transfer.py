import json

import pytest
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

from madk_core.cli import main
from madk_core.errors import ConflictError, PolicyViolation
from madk_core.github_adapter import GitHubProjectAdapter


@pytest.fixture
def transfer():
    client = FakeGitHubClient()
    adapter = GitHubProjectAdapter(
        client,
        PROJECT_REPOSITORY,
        config_path=".madk/project.json",
        agents_path=".madk/agents.json",
    )
    adapter.publish_assignment(assignment_packet(), actor_credential=LEADER_CREDENTIAL)
    adapter.register_session("session-worker-a", actor_credential=WORKER_CREDENTIAL)
    adapter.publish_handoff(handoff_report(), actor_credential=WORKER_CREDENTIAL)
    new = assignment_packet() | {
        "assignment_id": "asg_next",
        "preferred_worker_agent_id": "worker-b",
    }
    adapter.publish_assignment(new, actor_credential=LEADER_CREDENTIAL)
    adapter.register_session("session-worker-b", actor_credential=WORKER_B_CREDENTIAL)
    return adapter


def verify(adapter, credential=WORKER_B_CREDENTIAL, session="session-worker-b"):
    return adapter.verify_transfer(
        ISSUE_REF, "asg_next", handoff_report()["handoff_id"], session, actor_credential=credential
    )


def test_read_only_transfer(transfer):
    before = transfer.client.put_count
    result = verify(transfer)
    assert result["report"] == handoff_report()
    assert result["packet"]["assignment_id"] == "asg_next"
    assert not result["lease_granted"] and result["requires_leader_confirmation"]
    assert transfer.client.put_count == before and len(transfer.client.comments) == 3


def test_wrong_worker_or_session(transfer):
    with pytest.raises(PolicyViolation, match="another Worker"):
        verify(transfer, WORKER_CREDENTIAL, "session-worker-a")
    with pytest.raises(PolicyViolation, match="not owned"):
        verify(transfer, session="session-worker-a")


def test_tip_drift(transfer):
    transfer.client.branch_head_sha = "b" * 40
    transfer.client.compare_status = "behind"
    with pytest.raises(ConflictError, match="tip moved"):
        verify(transfer)


def test_partial_publication(transfer):
    transfer.client.comments.pop(1)
    with pytest.raises(ConflictError, match="Incomplete"):
        verify(transfer)


def test_superseded_assignment(transfer, monkeypatch):
    later = assignment_packet() | {"assignment_id": "asg_later"}
    with pytest.raises(ConflictError):
        transfer.publish_assignment(later, actor_credential=LEADER_CREDENTIAL)
    # Simulate an older publisher writing the now-forbidden transition.
    with monkeypatch.context() as legacy:
        legacy.setattr("madk_core.delivery.guard_transition", lambda *_: None)
        transfer.publish_assignment(later, actor_credential=LEADER_CREDENTIAL)
    with pytest.raises(ConflictError, match="Stale"):
        verify(transfer)


def test_export(transfer, tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "test")
    monkeypatch.setenv("MADK_AGENT_CREDENTIAL", WORKER_B_CREDENTIAL)
    monkeypatch.setattr(
        "madk_core.github_cli.GitHubClient", lambda *args, **kwargs: transfer.client
    )
    out = tmp_path / "new"
    args = [
        "github",
        "verify-transfer",
        "--project-repository",
        PROJECT_REPOSITORY,
        "--config-path",
        ".madk/project.json",
        "--agents-path",
        ".madk/agents.json",
        "--issue",
        ISSUE_REF,
        "--assignment-id",
        "asg_next",
        "--handoff-id",
        handoff_report()["handoff_id"],
        "--session-id",
        "session-worker-b",
        "--output-dir",
        str(out),
    ]
    assert main(args) == 0
    assert json.loads((out / "packet.json").read_bytes()) == verify(transfer)["packet"]
    assert json.loads((out / "report.json").read_bytes()) == handoff_report()
    assert main(args) == 2


def test_transfer_cannot_redirect_the_same_branch_to_another_repo():
    adapter = GitHubProjectAdapter(FakeGitHubClient(), PROJECT_REPOSITORY)
    adapter.publish_assignment(assignment_packet(), actor_credential=LEADER_CREDENTIAL)
    adapter.register_session("session-worker-a", actor_credential=WORKER_CREDENTIAL)
    adapter.publish_handoff(handoff_report(), actor_credential=WORKER_CREDENTIAL)
    new = assignment_packet() | {
        "assignment_id": "asg_next",
        "preferred_worker_agent_id": "worker-b",
        "delivery_repository": PROJECT_REPOSITORY,
    }
    with pytest.raises(ConflictError, match="delivery repository"):
        adapter.publish_assignment(new, actor_credential=LEADER_CREDENTIAL)
    assert len(adapter.read_events()) == 3
