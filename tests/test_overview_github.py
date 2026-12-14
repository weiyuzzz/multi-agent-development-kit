import json
import sqlite3
import time
from contextlib import ExitStack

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
from madk_core.overview.__main__ import main
from madk_core.overview.github import SnapshotClient, github_page
from madk_core.worker_host.service import WorkerHost
from madk_core.worker_host.store import HostControl, StateStore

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
    html = github_page(client, PROJECT_REPOSITORY)
    assert "模拟环境" not in html and "GitHub · 私有只读快照" in html
    assert "2 条事件" in html and SHA[:12] in html
    assert ISSUE_REF in html and PACKET["assignment_id"] in html
    assert "worker-a" in html and "worker-b" in html
    assert 'data-state="active"' in html and "租约 · 未知" in html
    assert "session-worker-a" not in html  # registration alone cannot bind a task
    assert "credential" not in html and PACKET["goal"] not in html
    for agent in agent_registry()["agents"]:
        assert agent["account_id"] not in html
        assert agent["credential_sha256"] not in html
    project.publish_handoff(handoff_report(), actor_credential=WORKER_CREDENTIAL)
    html = github_page(client, PROJECT_REPOSITORY)
    assert 'data-state="handed_off"' in html and "session-worker-a" in html
    assert "3 条事件" in html and "租约 · 未知" in html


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
        github_page(Reads(project.client), PROJECT_REPOSITORY)


def test_public_repository_denied(project, monkeypatch):
    monkeypatch.setattr(project.client, "get_json", lambda path: {"private": False})
    with pytest.raises(PolicyViolation):
        github_page(Reads(project.client), PROJECT_REPOSITORY)


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_transport_denies_mutation(method, monkeypatch):
    client = SnapshotClient("unused")
    monkeypatch.setattr(client, "_opener", lambda *a, **kw: pytest.fail("network request"))
    with pytest.raises(PermissionError):
        client.request_json(method, "/repos/example/project")


def test_failure_no_output(monkeypatch, capsys):
    def fail(*args, **kwargs):
        raise RuntimeError("private response marker")

    monkeypatch.setenv("GITHUB_TOKEN", "unused")
    monkeypatch.setattr(SnapshotClient, "get_json", fail)
    with pytest.raises(SystemExit) as error:
        main(["--project-repository", PROJECT_REPOSITORY])
    assert error.value.code == 2
    captured = capsys.readouterr()
    assert not captured.out and "private response marker" not in captured.err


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
    html = github_page(Reads(project.client), PROJECT_REPOSITORY)
    assert html.count('data-state="active"') == 2
    assert "多条待核对" in html
    for key in (PACKET["assignment_id"], "asg_other"):
        assert html.count(key) == 2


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
    assert "租约 · 未知" in github_page(client, PROJECT_REPOSITORY)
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
    html = github_page(client, PROJECT_REPOSITORY)
    assert "租约 · 已释放" in html and 'data-state="in_review"' in html
    events[-1]["payload"]["stopped_session"] = "another"
    with pytest.raises(ValueError):
        github_page(client, PROJECT_REPOSITORY)


def test_no_packet_without_ownership_history(project, monkeypatch):
    monkeypatch.setattr(GitHubProjectAdapter, "read_events", lambda self: [])
    with pytest.raises(ValueError):
        github_page(Reads(project.client), PROJECT_REPOSITORY)


def test_local_host_refresh(project, tmp_path):

    store = StateStore(tmp_path)
    control = HostControl(store, PACKET["project_id"], "worker-a")
    control.request("pause")
    other = HostControl(store, "unrelated", "worker-b")

    def page():
        return github_page(Reads(project.client), PROJECT_REPOSITORY, host_state_dir=tmp_path)

    with WorkerHost(other).session():
        assert "最近心跳 未知" in page()
        assert "离线</span>" not in page()
        with WorkerHost(control, capabilities=("private-marker",)).session():
            html = page()
            assert "在线 Worker</small><b>1 / " in html
            assert "心跳正常" in html and "最近心跳 未知" in html
            assert "private-marker" not in html and str(tmp_path) not in html
        assert "离线</span>" in page()
        assert "在线 Worker</small><b>0 / " in page()


@pytest.mark.parametrize("offset,label", [(-120, "已过期"), (120, "未知")])
def test_bad_heartbeat_not_online(project, tmp_path, offset, label):

    control = HostControl(StateStore(tmp_path), PACKET["project_id"], "worker-a")
    with WorkerHost(control, clock=lambda: time.time() + offset).session():
        html = github_page(Reads(project.client), PROJECT_REPOSITORY, host_state_dir=tmp_path)
        assert "在线 Worker</small><b>0 / " in html
        assert f"心跳{label}" in html.split("<strong>worker-a</strong>")[1].split("</summary>")[0]


def test_host_source_read_only(tmp_path):

    with pytest.raises(sqlite3.OperationalError):
        StateStore(tmp_path / "missing", read_only=True)
    assert not (tmp_path / "missing").exists()
    StateStore(tmp_path)
    with pytest.raises(sqlite3.OperationalError):
        HostControl(StateStore(tmp_path, read_only=True), "project", "worker").request("pause")
    with pytest.raises(SystemExit):
        main(["--host-state-dir", str(tmp_path)])


def test_watch_resamples_host(project, tmp_path, monkeypatch):
    from madk_core.overview import github

    control = HostControl(StateStore(tmp_path), PACKET["project_id"], "worker-a")
    output = tmp_path / "dashboard.html"
    monkeypatch.setenv("GITHUB_TOKEN", "unused")
    monkeypatch.setattr(github, "SnapshotClient", lambda token: Reads(project.client))
    snapshots = []

    def wait(seconds):
        assert seconds == 30
        snapshots.append(output.read_text(encoding="utf-8"))
        if len(snapshots) == 2:
            raise KeyboardInterrupt
        control.request("stop")
        assert not host.poll()
        session.close()

    host = WorkerHost(control)
    with ExitStack() as session:
        session.enter_context(host.session())
        monkeypatch.setattr(time, "sleep", wait)
        with pytest.raises(KeyboardInterrupt):
            main(
                [
                    "--project-repository",
                    PROJECT_REPOSITORY,
                    "--host-state-dir",
                    str(tmp_path),
                    "--refresh-seconds",
                    "30",
                    "--watch",
                    "30",
                    "--output",
                    str(output),
                ]
            )
    assert "在线 Worker</small><b>1 / " in snapshots[0]
    assert "在线 Worker</small><b>0 / " in snapshots[1]
    assert all("location.reload(), 30000" in page for page in snapshots)
