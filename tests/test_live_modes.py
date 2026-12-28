"""Offline exercises of the real opt-in runner. All HTTP clients are replaced."""

import json
import os
from pathlib import Path

import pytest
import yaml
from integration import test_github_live as live
from test_github_adapter import BUSINESS_REPOSITORY as BUSINESS
from test_github_adapter import (
    CHECKPOINT_SHA,
    GITHUB_USER_ID,
    LEADER_CREDENTIAL,
    WORKER_CREDENTIAL,
    FakeGitHubClient,
    agent_registry,
)
from test_github_adapter import PROJECT_REPOSITORY as PROJECT

from madk_core.cli import main
from madk_core.errors import PolicyViolation
from madk_core.github_client import GitHubFile


class FixtureClient(FakeGitHubClient):
    def __init__(self, user, shared):
        super().__init__()
        self.authenticated_user["id"] = user
        self.files, self.comments, self.writes = shared
        self.branch_name = "madk-live/checkpoint"
        self.branch_head_sha = "b" * 40

    def get_json(self, path, *, params=None):
        if path == f"/repos/{BUSINESS}":
            return {
                "full_name": BUSINESS,
                "private": not self.public,
                "visibility": "public" if self.public else "private",
            }
        if "/compare/" in path:
            return {"status": "behind" if path.endswith(CHECKPOINT_SHA) else "diverged"}
        if "/commits/" in path:
            return {"sha": path.split("/")[-1]}
        return super().get_json(path, params=params)

    def post_json(self, path, payload):
        self.writes.append((self.authenticated_user["id"], payload["body"]))
        if path.endswith("/issues"):
            return self.issue
        self.next_comment_id = len(self.comments) + 1
        return super().post_json(path, payload)

    def request_json(self, method, path, *, payload=None):
        if method == "DELETE":
            self.comments[:] = [c for c in self.comments if c["id"] != int(path.split("/")[-1])]
        else:
            assert method == "PATCH" and payload == {"state": "closed"}
            self.issue.update(payload)


def setup_run(monkeypatch, *, public=False, split=True, same_user=False):
    for key in list(os.environ):
        if key.startswith("MADK_LIVE_"):
            monkeypatch.delenv(key)
    env = {
        "PROJECT_REPOSITORY": PROJECT,
        "BUSINESS_REPOSITORY": BUSINESS,
        "APPROVED_REPOSITORIES": f"{PROJECT},{BUSINESS}",
        "CONFIRM": live._CONFIRMATION,
        "LEADER_AGENT_ID": "leader-a",
        "WORKER_AGENT_ID": "worker-a",
        "DISABLED_AGENT_ID": "worker-b",
        "LEADER_CREDENTIAL": LEADER_CREDENTIAL,
        "WORKER_CREDENTIAL": WORKER_CREDENTIAL,
    }
    if split:
        env.update(LEADER_GITHUB_TOKEN="leader", WORKER_GITHUB_TOKEN="worker")
    else:
        env.update(GITHUB_TOKEN="leader")
    if public:
        env.update(PUBLIC_BUSINESS=BUSINESS)
    for k, v in env.items():
        monkeypatch.setenv("MADK_LIVE_" + k, v)
    uid = GITHUB_USER_ID + int(split and not same_user)
    registry = agent_registry()
    registry["agents"][1]["github_user_id"] = uid
    registry["agents"][2]["status"] = "disabled"
    files = FakeGitHubClient().files
    config = json.loads(files[PROJECT, ".madk/project.json"].content)
    template = Path(__file__).parents[1] / "examples/live-github-fixture/project/.madk/project.yml"
    plan = yaml.safe_load(template.read_text(encoding="utf-8"))["policies"]["dispatch"]
    assert plan["paused"] is True
    plan["paused"] = False
    plan["outcomes"] = {f"{BUSINESS}#12": plan["outcomes"]["OWNER/madk-live-business#1"]}
    config["policies"]["dispatch"] = plan
    files[PROJECT, ".madk/project.json"] = GitHubFile(json.dumps(config), "config")
    files[PROJECT, ".madk/agents.json"] = GitHubFile(json.dumps(registry), "agents")
    project = {
        "project_repository": PROJECT,
        "business_repository": BUSINESS,
        "allow_mutations": True,
        "fixture_type": "madk-live-project-fixture",
    }
    business = {
        "business_repository": BUSINESS,
        "fixture_type": "madk-live-business-fixture",
        "handoff_branch": "madk-live/checkpoint",
        "checkpoint_commit": CHECKPOINT_SHA,
        "diverged_checkpoint_commit": "c" * 40,
    }
    if not public:
        business["project_repository"] = PROJECT
    files[PROJECT, ".madk/live-test-fixture.json"] = GitHubFile(json.dumps(project), "p")
    files[BUSINESS, ".madk-live-test-fixture.json"] = GitHubFile(json.dumps(business), "b")
    shared = files, [], []
    clients = {
        "leader": FixtureClient(GITHUB_USER_ID, shared),
        "worker": FixtureClient(uid, shared),
    }
    for client in clients.values():
        client.public = public
    monkeypatch.setattr(live, "GitHubClient", lambda token, **kwargs: clients[token])
    return clients


@pytest.mark.parametrize("public", [True, False])
@pytest.mark.parametrize(("split", "same_user"), [(False, True), (True, False), (True, True)])
def test_complete_runner(monkeypatch, public, split, same_user):
    clients = setup_run(monkeypatch, public=public, split=split, same_user=same_user)
    live.test_real_github_leader_worker_assignment_handoff_and_reconciliation()
    leader = clients["leader"]
    assert leader.issue["state"] == "closed"
    assert len(leader.comments) == 2
    assert leader.writes[1][0] == GITHUB_USER_ID
    assert leader.writes[2][0] == clients["worker"].authenticated_user["id"]
    for _, body in leader.writes:
        for private in (PROJECT, LEADER_CREDENTIAL, WORKER_CREDENTIAL, "credential_sha256"):
            assert private not in body


@pytest.mark.parametrize(
    "problem", ["public_project", "no_approval", "wrong_user", "partial", "mixed", "swapped"]
)
def test_refuse_before_writes(monkeypatch, problem):
    clients = setup_run(monkeypatch, public=True)
    if problem == "public_project":
        monkeypatch.setattr(
            clients["leader"],
            "get_json",
            lambda path: {"private": False, "visibility": "public", "full_name": PROJECT},
        )
    elif problem == "no_approval":
        monkeypatch.delenv("MADK_LIVE_PUBLIC_BUSINESS")
    elif problem == "partial":
        monkeypatch.delenv("MADK_LIVE_WORKER_GITHUB_TOKEN")
    elif problem == "mixed":
        monkeypatch.setenv("MADK_LIVE_GITHUB_TOKEN", "leader")
    elif problem == "swapped":
        monkeypatch.setenv("MADK_LIVE_WORKER_CREDENTIAL", LEADER_CREDENTIAL)
    else:
        clients["worker"].authenticated_user["id"] = 999
    with pytest.raises((PolicyViolation, pytest.fail.Exception)):
        live.test_real_github_leader_worker_assignment_handoff_and_reconciliation()
    assert not clients["leader"].writes
    assert all(c.put_count == 0 for c in clients.values())


@pytest.mark.parametrize("problem", ["missing", "paused", "scope", "number"])
def test_fixture_plan_precedes_session_and_dispatch(monkeypatch, problem):
    clients = setup_run(monkeypatch)
    leader = clients["leader"]
    key = PROJECT, ".madk/project.json"
    config = json.loads(leader.files[key].content)
    plan = config["policies"]["dispatch"]
    if problem == "missing":
        del config["policies"]["dispatch"]
    elif problem == "paused":
        plan["paused"] = True
    elif problem == "scope":
        plan["outcomes"][f"{BUSINESS}#12"]["scope"] = ["another.py"]
    else:
        leader.issue["number"] = 13
    leader.files[key] = GitHubFile(json.dumps(config), "new-config")
    with pytest.raises((PolicyViolation, pytest.fail.Exception)):
        live.test_real_github_leader_worker_assignment_handoff_and_reconciliation()
    assert all(client.put_count == 0 for client in clients.values())
    assert not leader.comments
    if problem == "number":
        assert len(leader.writes) == 1 and leader.issue["state"] == "closed"
    else:
        assert not leader.writes


def test_device_identity(monkeypatch, capsys):
    client = setup_run(monkeypatch)["worker"]
    monkeypatch.setattr("madk_core.github_cli.GitHubClient", lambda *args, **kwargs: client)
    monkeypatch.setenv("GITHUB_TOKEN", "worker")
    monkeypatch.setenv("MADK_AGENT_CREDENTIAL", WORKER_CREDENTIAL)
    args = ["github", "whoami", "--project-repository", PROJECT, "--actor-id"]
    assert main(args + ["worker-a"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "agent_id": "worker-a",
        "github_user_id": GITHUB_USER_ID + 1,
        "project_id": "project-a",
        "is_leader": False,
    }
    assert main(args + ["leader-a"]) == 2
    assert not client.writes and not client.put_count


def test_public_project_blocks_direct_adapter_writes(monkeypatch):
    client = setup_run(monkeypatch)["leader"]
    real_get = client.get_json

    def get(path, **kwargs):
        if path == f"/repos/{PROJECT}":
            return {"full_name": PROJECT, "private": False, "visibility": "public"}
        return real_get(path, **kwargs)

    monkeypatch.setattr(client, "get_json", get)
    adapter = live.GitHubProjectAdapter(client, PROJECT)
    with pytest.raises(PolicyViolation, match="private"):
        adapter.register_session("test-session", actor_credential=LEADER_CREDENTIAL)
    with pytest.raises(PolicyViolation, match="private"):
        adapter.write_event_snapshot({})
    assert not client.writes and not client.put_count
