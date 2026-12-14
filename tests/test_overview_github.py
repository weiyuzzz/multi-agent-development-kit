import json

import pytest
from test_github_adapter import (
    ISSUE_REF,
    LEADER_CREDENTIAL,
    PROJECT_REPOSITORY,
    WORKER_CREDENTIAL,
    FakeGitHubClient,
    agent_registry,
    assignment_packet,
    handoff_report,
)

from madk_core.errors import PolicyViolation
from madk_core.github_adapter import GitHubProjectAdapter
from madk_core.github_client import GitHubFile
from madk_core.overview.github import SnapshotClient, github_snapshot

SHA = "a" * 40
PACKET = assignment_packet()
PATH = ".madk/assignments/" + PACKET["assignment_id"] + ".json"


class Reads:
    """No write methods. Every Contents request must use the resolved SHA."""

    def __init__(self, fixture):
        self.fixture = fixture

    def get_json(self, path, *, params=None):
        root = f"/repos/{PROJECT_REPOSITORY}"
        if path == root:
            return self.fixture.get_json(path)
        if path == root + "/commits/HEAD":
            return {"sha": SHA}
        assert path == root + "/contents/.madk/assignments"
        assert params == {"ref": SHA}
        return [
            {"name": path.split("/")[-1], "type": "file"}
            for repo, path in self.fixture.files
            if repo == PROJECT_REPOSITORY and path.startswith(".madk/assignments/")
        ]

    def get_contents(self, repository, path, *, ref):
        assert repository == PROJECT_REPOSITORY and ref == SHA
        return self.fixture.get_contents(repository, path, ref=ref)


@pytest.fixture
def project():
    client = FakeGitHubClient()
    adapter = GitHubProjectAdapter(client, PROJECT_REPOSITORY)
    adapter.publish_assignment(PACKET, actor_credential=LEADER_CREDENTIAL)
    adapter.register_session("session-worker-a", actor_credential=WORKER_CREDENTIAL)
    return adapter


def test_private_snapshot(project):
    client = Reads(project.client)
    data = github_snapshot(client, PROJECT_REPOSITORY)
    assert data["event_count"] == 2 and data["revision"] == SHA
    assert github_snapshot(client, PROJECT_REPOSITORY, data) is data
    row, = data["assignments"]
    assert row["issue_ref"] == ISSUE_REF and row["assignment_id"] == PACKET["assignment_id"]
    assert {w["agent_id"] for w in data["workers"]} == {"worker-a", "worker-b", "worker-installation"}
    assert row["status"] == "active" and row["lease_status"] == "unknown"
    assert row["session_id"] is None  # registration alone cannot bind a task
    assert "credential" not in str(data) and PACKET["goal"] not in str(data)
    for agent in agent_registry()["agents"]:
        assert agent["account_id"] not in str(data)
        assert agent["credential_sha256"] not in str(data)
    project.publish_handoff(handoff_report(), actor_credential=WORKER_CREDENTIAL)
    data = github_snapshot(client, PROJECT_REPOSITORY)
    row, = data["assignments"]
    assert row["status"] == "handed_off" and row["session_id"] == "session-worker-a"
    assert data["event_count"] == 3 and row["lease_status"] == "unknown"


@pytest.mark.parametrize(
    "change",
    [
        {"project_id": "foreign"},
        {"preferred_worker_agent_id": "worker-b"},
        {"branch": "other"},
        {"issue_ref": "elsewhere/work#12"},
        {"points": 5},
    ],
)
def test_packet_mismatch(project, change):
    project.client.files[PROJECT_REPOSITORY, PATH] = GitHubFile(
        json.dumps(PACKET | change), "edited"
    )
    with pytest.raises(ValueError):
        github_snapshot(Reads(project.client), PROJECT_REPOSITORY)


def test_public_repository_denied(project, monkeypatch):
    monkeypatch.setattr(project.client, "get_json", lambda path: {"private": False})
    with pytest.raises(PolicyViolation):
        github_snapshot(Reads(project.client), PROJECT_REPOSITORY)


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_transport_denies_mutation(method, monkeypatch):
    client = SnapshotClient("unused")
    monkeypatch.setattr(client, "_opener", lambda *a, **kw: pytest.fail("network request"))
    with pytest.raises(PermissionError):
        client.request_json(method, "/repos/example/project")


def test_multiple_active_records_do_not_select_a_winner(project, monkeypatch):
    packet = PACKET | {"assignment_id": "asg_other", "issue_ref": "acme/business#13"}
    path = ".madk/assignments/asg_other.json"
    project.client.files[PROJECT_REPOSITORY, path] = GitHubFile(json.dumps(packet), "other")
    events = project.read_events()
    created = events[0]
    other = created | {
        "event_id": "evt_other",
        "aggregate_id": "asg_other",
        "payload": created["payload"] | {"issue_ref": packet["issue_ref"]},
    }
    monkeypatch.setattr(GitHubProjectAdapter, "read_events", lambda self: [*events, other])
    rows = github_snapshot(Reads(project.client), PROJECT_REPOSITORY)["assignments"]
    assert len(rows) == 2 and all(row["status"] == "active" for row in rows)
    assert {row["assignment_id"] for row in rows} == {PACKET["assignment_id"], "asg_other"}


def test_delivery_requires_explicit_matching_release(project, monkeypatch):
    events = project.read_events()
    packet = PACKET
    key = packet["assignment_id"]
    sid = "session-worker-a"
    payload = {
        "assignment_id": key,
        "from_session_id": sid,
        "branch": packet["branch"],
        "issue_ref": ISSUE_REF,
        "checkpoint_commit": "b" * 40,
    }
    events.append(
        {
            "project_id": "project-a",
            "event_type": "assignment.delivered",
            "aggregate_type": "assignment",
            "aggregate_id": key,
            "actor_id": "worker-a",
            "payload": payload,
        }
    )
    monkeypatch.setattr(GitHubProjectAdapter, "read_events", lambda self: events)
    client = Reads(project.client)
    assert github_snapshot(client, PROJECT_REPOSITORY)["assignments"][0]["lease_status"] == "unknown"
    events.append(
        {
            "project_id": "project-a",
            "event_type": "lease.released",
            "aggregate_type": "execution_lease",
            "aggregate_id": "delivery-" + key,
            "actor_id": "leader-a",
            "payload": payload | {"stopped_session": sid, "reason": "pr_created"},
        }
    )
    row, = github_snapshot(client, PROJECT_REPOSITORY)["assignments"]
    assert row["lease_status"] == "released" and row["status"] == "in_review"
    events[-1]["payload"]["stopped_session"] = "another"
    with pytest.raises(ValueError):
        github_snapshot(client, PROJECT_REPOSITORY)


def test_no_packet_without_ownership_history(project, monkeypatch):
    monkeypatch.setattr(GitHubProjectAdapter, "read_events", lambda self: [])
    with pytest.raises(ValueError):
        github_snapshot(Reads(project.client), PROJECT_REPOSITORY)
