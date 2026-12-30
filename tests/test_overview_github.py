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
from madk_core.overview.trace import trace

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
    (row,) = data["assignments"]
    assert row["issue_ref"] == ISSUE_REF and row["assignment_id"] == PACKET["assignment_id"]
    assert {w["agent_id"] for w in data["workers"]} == {
        "worker-a",
        "worker-b",
        "worker-installation",
    }
    assert row["status"] == "active" and row["lease_status"] == "unknown"
    assert row["session_id"] is None  # registration alone cannot bind a task
    assert "credential" not in str(data) and PACKET["goal"] not in str(data)
    for agent in agent_registry()["agents"]:
        assert agent["account_id"] not in str(data)
        assert agent["credential_sha256"] not in str(data)
    project.publish_handoff(handoff_report(), actor_credential=WORKER_CREDENTIAL)
    data = github_snapshot(client, PROJECT_REPOSITORY)
    (row,) = data["assignments"]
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
    events.append(
        events[1] | {"event_type": "session.status_changed", "payload": {"status": "waiting_input"}}
    )
    before = github_snapshot(client, PROJECT_REPOSITORY)
    assert before["assignments"][0]["lease_status"] == "unknown"
    assert trace(before, PROJECT_REPOSITORY)["rows"][0]["activity"] == "waiting_input"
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
    after = github_snapshot(client, PROJECT_REPOSITORY)
    (row,) = after["assignments"]
    assert row["lease_status"] == "released" and row["status"] == "in_review"
    assert trace(after, PROJECT_REPOSITORY)["rows"][0]["activity"] == "unknown"
    assert after["sessions"] == before["sessions"]
    assert row["evidence"]["released_by"] == "leader-a"
    assert row["evidence"]["release_id"] == "delivery-" + key
    for field, wrong in (("reason", "timeout"), ("checkpoint_commit", "c" * 40)):
        original = events[-1]["payload"][field]
        events[-1]["payload"][field] = wrong
        with pytest.raises(ValueError):
            github_snapshot(client, PROJECT_REPOSITORY)
        events[-1]["payload"][field] = original
    events[-1]["payload"]["stopped_session"] = "another"
    with pytest.raises(ValueError):
        github_snapshot(client, PROJECT_REPOSITORY)


def test_no_packet_without_ownership_history(project, monkeypatch):
    monkeypatch.setattr(GitHubProjectAdapter, "read_events", lambda self: [])
    with pytest.raises(ValueError):
        github_snapshot(Reads(project.client), PROJECT_REPOSITORY)


def test_handoff_links_only_verified_attempts(project):
    report = handoff_report()
    project.publish_handoff(report, actor_credential=WORKER_CREDENTIAL)
    project.publish_assignment(
        PACKET | {"assignment_id": "replacement", "preferred_worker_agent_id": "worker-b"},
        actor_credential=LEADER_CREDENTIAL,
    )
    client = Reads(project.client)
    rows = {r["agent_id"]: r for r in github_snapshot(client, PROJECT_REPOSITORY)["assignments"]}
    old = rows["worker-a"]["evidence"]
    assert old["next"] == "replacement"
    assert rows["worker-b"]["evidence"]["previous"] == PACKET["assignment_id"]
    assert old["report"] == "matched" and old["handoff_id"] == report["handoff_id"]
    assert old["checkpoint"] == report["checkpoint_commit"] and old["reported_at"]
    assert old["tests"] == old["files"] == old["remaining"] == 1
    assert old["blockers"] == 0 and "released_by" not in old
    assert "Created the API route" not in str(rows) and "pytest" not in str(rows)

    path = ".madk/handoffs/" + report["handoff_id"] + ".json"
    for change in (
        {"project_id": "foreign"},
        {"from_session_id": "other"},
        {"issue_ref": "acme/other#12"},
        {"checkpoint_pushed": False},
        {"checkpoint_commit": "f" * 40},
    ):
        project.client.files[PROJECT_REPOSITORY, path] = GitHubFile(
            json.dumps(report | change), "x"
        )
        rows = github_snapshot(client, PROJECT_REPOSITORY)["assignments"]
        assert all("next" not in r["evidence"] and "previous" not in r["evidence"] for r in rows)
        assert (
            next(r for r in rows if r["agent_id"] == "worker-a")["evidence"]["report"] == "mismatch"
        )


def test_started_session_ends_without_release(project, monkeypatch):
    events = project.read_events()
    start = events[0] | {
        "event_type": "assignment.started",
        "actor_id": "worker-a",
        "payload": {"session_id": "session-worker-a", "lease_id": "lease-one"},
    }
    ended = events[1] | {"event_type": "session.status_changed", "payload": {"status": "ended"}}
    events.extend([start, ended])
    monkeypatch.setattr(GitHubProjectAdapter, "read_events", lambda self: events)
    data = github_snapshot(Reads(project.client), PROJECT_REPOSITORY)
    (row,) = data["assignments"]
    assert row["lease_status"] == "held" and row["session_id"] == "session-worker-a"
    assert row["evidence"]["lease_id"] == "lease-one" and "kind" not in row["evidence"]
    assert data["sessions"][0]["status"] == "ended"
    assert data["sessions"][0]["status_at"]
    start["actor_id"] = "worker-b"
    with pytest.raises(ValueError):
        github_snapshot(Reads(project.client), PROJECT_REPOSITORY)


def test_delivery_artifact_and_safe_pull(project, monkeypatch):
    import hashlib

    report = handoff_report()
    doc = {
        k: report[k]
        for k in (
            "schema_version",
            "assignment_id",
            "project_id",
            "issue_ref",
            "branch",
            "from_session_id",
            "checkpoint_commit",
            "tests_run",
            "completed",
            "changed_files",
        )
    }
    doc.update(base="main", pr_url="https://github.com/acme/business/pull/42")
    payload = {
        k: doc[k]
        for k in (
            "assignment_id",
            "from_session_id",
            "issue_ref",
            "branch",
            "checkpoint_commit",
            "pr_url",
        )
    }
    payload["report_sha256"] = hashlib.sha256(
        json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    events = project.read_events()
    events.append(
        events[0]
        | {
            "event_type": "assignment.delivered",
            "actor_id": "worker-a",
            "payload": payload,
        }
    )
    monkeypatch.setattr(GitHubProjectAdapter, "read_events", lambda self: events)
    client = Reads(project.client)

    def evidence():
        return github_snapshot(client, PROJECT_REPOSITORY)["assignments"][0]["evidence"]

    assert evidence()["report"] == "missing"
    path = ".madk/deliveries/" + doc["assignment_id"] + ".json"
    project.client.files[PROJECT_REPOSITORY, path] = GitHubFile(json.dumps(doc), "x")
    row = evidence()
    assert row["pull"] == 42 and row["report"] == "matched" and row["tests"] == 1
    assert "pr_url" not in row and "report_sha256" not in row
    payload["report_sha256"] = "0" * 64
    assert evidence()["report"] == "mismatch"
    for url in ("https://github.com/other/business/pull/42", doc["pr_url"] + "?private", "bad"):
        payload["pr_url"] = url
        assert evidence()["pull"] is None and url not in str(evidence())
    del payload["checkpoint_commit"]
    assert evidence()["checkpoint"] is None and evidence()["report"] == "incomplete"


def test_recover_unavailable_report_without_revision_change(project, monkeypatch):
    project.publish_handoff(handoff_report(), actor_credential=WORKER_CREDENTIAL)
    client = Reads(project.client)
    original = client.get_contents

    def offline(repository, path, *, ref):
        if path.startswith(".madk/handoffs/"):
            raise OSError("private upstream details")
        return original(repository, path, ref=ref)

    monkeypatch.setattr(client, "get_contents", offline)
    first = github_snapshot(client, PROJECT_REPOSITORY)
    assert first["assignments"][0]["evidence"]["report"] == "unavailable"
    assert "private upstream" not in str(first)
    monkeypatch.setattr(client, "get_contents", original)
    second = github_snapshot(client, PROJECT_REPOSITORY, first)
    assert second["assignments"][0]["evidence"]["report"] == "matched"


def test_transfer_branch_conflict_and_foreign_event(project, monkeypatch):
    project.publish_handoff(handoff_report(), actor_credential=WORKER_CREDENTIAL)
    packet = PACKET | {
        "assignment_id": "wrong-branch",
        "preferred_worker_agent_id": "worker-b",
        "branch": "unrelated",
    }
    path = ".madk/assignments/wrong-branch.json"
    project.client.files[PROJECT_REPOSITORY, path] = GitHubFile(json.dumps(packet), "x")
    events = project.read_events()
    events.append(
        events[0]
        | {
            "aggregate_id": "wrong-branch",
            "payload": events[0]["payload"]
            | {
                "preferred_worker_agent_id": "worker-b",
                "branch": "unrelated",
            },
        }
    )
    monkeypatch.setattr(GitHubProjectAdapter, "read_events", lambda self: events)
    rows = github_snapshot(Reads(project.client), PROJECT_REPOSITORY)["assignments"]
    original = next(r for r in rows if r["agent_id"] == "worker-a")
    assert original["evidence"]["transfer_conflict"] and "next" not in original["evidence"]
    events[-1]["project_id"] = "foreign"
    with pytest.raises(ValueError):
        github_snapshot(Reads(project.client), PROJECT_REPOSITORY)


def test_pr_must_target_the_packet_delivery_repository(project, monkeypatch):
    packet = PACKET | {"delivery_repository": PROJECT_REPOSITORY}
    project.client.files[PROJECT_REPOSITORY, PATH] = GitHubFile(json.dumps(packet), "x")
    events = project.read_events()
    monkeypatch.setattr(GitHubProjectAdapter, "read_events", lambda self: events)
    client = Reads(project.client)
    with pytest.raises(ValueError):
        github_snapshot(client, PROJECT_REPOSITORY)
    events[0]["payload"]["delivery_repository"] = PROJECT_REPOSITORY
    payload = {
        "assignment_id": PACKET["assignment_id"],
        "issue_ref": ISSUE_REF,
        "from_session_id": "session-worker-a",
        "checkpoint_commit": SHA,
        "branch": packet["branch"],
        "pr_url": "https://github.com/acme/business/pull/7",
    }
    events.append(
        events[0]
        | {
            "event_type": "assignment.delivered",
            "actor_id": "worker-a",
            "payload": payload,
        }
    )
    (row,) = github_snapshot(client, PROJECT_REPOSITORY)["assignments"]
    assert row["evidence"]["pull"] is None
    payload["pr_url"] = f"https://github.com/{PROJECT_REPOSITORY}/pull/7"
    (row,) = github_snapshot(client, PROJECT_REPOSITORY)["assignments"]
    assert row["issue_ref"] == ISSUE_REF and row["evidence"]["pull"] == 7
    assert row["evidence"]["repository"] == PROJECT_REPOSITORY


def test_comment_check_refreshes_without_project_changes(project):
    from madk_core.overview.source import ProjectSource

    report = handoff_report()
    project.publish_handoff(report, actor_credential=WORKER_CREDENTIAL)
    comments = project.client.comments
    original = comments[-1].copy()

    class BusinessReads(Reads):
        def get_json(self, path, *, params=None):
            if path == "/repos/acme/business/issues/12/comments":
                assert params == {"per_page": 100}
                return comments
            if path in ("/repos/acme/business/issues", "/repos/acme/business/pulls"):
                return []
            return super().get_json(path, params=params)

    source = ProjectSource(PROJECT_REPOSITORY, "unused", business_repository="acme/business")
    source.client = BusinessReads(project.client)

    def evidence(status):
        source.next_check = 0
        data = source()
        assert "Created the API route" not in str(data)
        assert source.handoffs[PACKET["assignment_id"]][2] not in str(data)
        (task,) = data["assignments"]
        e = task["evidence"]
        assert e["comment"] == status
        assert e.get("comment_id") == (original["id"] if status == "matched" else None)
        assert e["written_at"] == "2026-12-10T12:00:00+00:00"
        assert e["report"] == "matched" and task["lease_status"] == "unknown"
        assert "comment" not in source.previous["assignments"][0]["evidence"]

    evidence("matched")
    comments.append(original.copy())
    evidence("duplicate")
    comments.pop()
    comments[-1]["body"] = original["body"].replace("project-a", "project-b")
    evidence("mismatch")
    comments.clear()
    evidence("missing")
    comments.extend([original] * 100)
    evidence("limited")
    comments[:] = [original]
    evidence("matched")


def test_comment_reads_bounded_by_repository_and_issue():
    from madk_core.overview.evidence import handoff_comments

    class Offline:
        def __init__(self):
            self.paths = []

        def get_json(self, path, *, params):
            self.paths.append(path)
            raise OSError("private")

    client = Offline()
    handoffs = {i: (f"acme/business#{i}", "id", "digest") for i in range(1, 5)}
    handoffs[5] = ("other/business#4", "id", "digest")
    handoffs[6] = ("Acme/Business#4", "id", "digest")
    assert handoff_comments(client, None, handoffs) == {}
    results = handoff_comments(client, {"repository": "acme/business"}, handoffs)
    assert client.paths == [f"/repos/acme/business/issues/{i}/comments" for i in (4, 3, 2)]
    assert 5 not in results and results[1] == {"comment": "skipped"}
    assert all(results[i] == {"comment": "unavailable"} for i in (2, 3, 4, 6))


def test_project_identifier_cannot_drift_across_refresh(project, monkeypatch):
    client = Reads(project.client)
    original = github_snapshot(client, PROJECT_REPOSITORY)
    config = project.load_project_config() | {"project_id": "foreign"}
    monkeypatch.setattr(GitHubProjectAdapter, "load_project_config", lambda self: config)
    with pytest.raises(ValueError, match="Inconsistent project snapshot"):
        github_snapshot(client, PROJECT_REPOSITORY, original | {"revision": "b" * 40})
