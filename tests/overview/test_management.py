import base64
import json
from contextlib import closing
from datetime import UTC, datetime, timedelta
from http.client import HTTPConnection
from types import SimpleNamespace

import pytest

from madk_core.global_registry import GlobalRegistry
from madk_core.overview import management
from madk_core.web_read_api import serve

REV = "a" * 40
NEXT = "b" * 40
SNAP = {
    "revision": REV,
    "leader": "leader",
    "project_id": "p",
    "paused": False,
    "workers": [{"agent_id": "one", "membership": "enabled"}],
}
PAUSE = {"revision": REV, "action": "pause"}


class Fake:
    revision = REV
    leader = True
    writes = 0

    def __init__(self):
        self.config = {"policies": {"dispatch": {"paused": False, "outcomes": {"original": 1}}}}

    def get_json(self, path):
        return {"sha": self.revision, "default_branch": "main"}

    def get_contents(self, repo, path, ref):
        assert repo == "test/private" and path == ".madk/project.json" and ref == REV
        return SimpleNamespace(content=json.dumps(self.config))

    def post_json(self, path, payload):
        self.writes += 1
        assert path == "/graphql"
        data = payload["variables"]["input"]
        assert data["expectedHeadOid"] == REV
        assert data["branch"] == {"repositoryNameWithOwner": "test/private", "branchName": "main"}
        (change,) = data["fileChanges"]["additions"]
        assert change["path"] == ".madk/project.json"
        self.config = json.loads(base64.b64decode(change["contents"]))
        self.revision = NEXT
        return {"data": {"createCommitOnBranch": {"commit": {"oid": NEXT}}}}


class Adapter:
    def __init__(self, client, repo, project_branch):
        self.client = client
        self.project_repository = repo
        self.branch = project_branch

    def check_identity(self, credential, agent):
        assert credential == "not-real" and agent == "leader"
        return {"is_leader": self.client.leader, "project_id": "p"}

    def load_project_config(self):
        assert self.branch == self.client.revision
        return json.loads(json.dumps(self.client.config))

    def load_agents_registry(self):
        return {
            "agents": [{"agent_id": "one", "account_id": "private-account", "status": "enabled"}]
        }


@pytest.fixture
def ops(tmp_path, monkeypatch):
    monkeypatch.setattr(management, "GitHubProjectAdapter", Adapter)
    return management.Management(
        Fake(), "test/private", "not-real", tmp_path / "audit", tmp_path / "registry"
    )


def test_confirm_once_and_preserve_fields(ops):
    assert not ops.propose(SNAP, PAUSE | {"revision": NEXT}, lambda: True)
    assert not ops.propose(SNAP, PAUSE | {"extra": "field"}, lambda: True)
    assert not ops.propose(SNAP, PAUSE | {"action": "resume"}, lambda: True)
    receipt = ops.propose(SNAP, PAUSE, lambda: True)
    assert not ops.propose(SNAP, PAUSE, lambda: True)
    assert not ops.client.writes
    assert ops.apply(lambda request: request["request_id"] == receipt["request_id"])
    assert not ops.apply(lambda _: True)
    assert ops.client.writes == 1
    assert ops.client.config["policies"]["dispatch"] == {
        "paused": True,
        "outcomes": {"original": 1},
    }
    assert ops.receipt["evidence"] == NEXT
    assert "not-real" not in ops.audit_path.read_text()


@pytest.mark.parametrize("reason", ["cancel", "expire", "revoked", "leader", "revision"])
def test_no_write_after_change(ops, monkeypatch, reason):
    active = [True]
    ops.propose(SNAP, PAUSE, lambda: active[0])

    def confirm(_):
        if reason == "expire":
            monkeypatch.setattr(management, "monotonic", lambda: float("inf"))
        if reason == "revoked":
            active[0] = False
        if reason == "leader":
            ops.client.leader = False
        if reason == "revision":
            ops.client.revision = NEXT
        return reason != "cancel"

    assert not ops.apply(confirm)
    if reason in {"expire", "revoked"}:
        assert ops.receipt["status"] == "expired"
    if reason == "cancel":
        assert ops.receipt["status"] == "cancelled"
    assert not ops.client.writes
    assert not ops.apply(lambda _: True)


@pytest.fixture
def registered(ops):
    registry = GlobalRegistry(ops.registry)
    registry.register(
        "account",
        {
            "schema_version": "1.0",
            "account_id": "private-account",
            "platform": "codex",
            "platform_account_id": "user",
            "username": "user",
            "status": "active",
        },
    )
    return registry


@pytest.mark.parametrize("stage", ["waiting", "confirming", "verifying"])
def test_quota_reset_invalidates_request(ops, registered, monkeypatch, stage):
    reset = datetime.now(UTC) + timedelta(seconds=60)
    body = {
        "revision": REV,
        "action": "quota",
        "agent": "one",
        "remaining": 0,
        "reset_at": reset.isoformat(),
    }
    assert ops.propose(SNAP, body, lambda: True)

    def advance():
        monkeypatch.setattr(management, "datetime", SimpleNamespace(now=lambda tz: reset))

    def confirm(_):
        if stage == "confirming":
            advance()
        return True

    if stage == "waiting":
        advance()
        ops.project(SNAP.copy(), {"one": "private-account"})
        assert not ops.pending
    elif stage == "verifying":
        verify = ops._verify

        def slow_verify(snapshot):
            adapter = verify(snapshot)
            advance()
            return adapter

        monkeypatch.setattr(ops, "_verify", slow_verify)
    assert not ops.apply(confirm)
    assert ops.receipt["status"] == "expired"
    assert not registered.read("quota")
    assert ops.propose(SNAP, PAUSE, lambda: True)


def test_quota_visible_without_account_identity(ops, registered):
    future = (datetime.now(UTC) + timedelta(hours=3)).isoformat()
    body = {"revision": REV, "action": "quota", "agent": "one", "remaining": 0, "reset_at": future}
    for change in (
        {"remaining": 101},
        {"remaining": False},
        {"agent": "other"},
        {"reset_at": "invalid"},
    ):
        assert not ops.propose(SNAP, body | change, lambda: True)
    assert ops.propose(SNAP, body, lambda: True)
    assert ops.apply(lambda _: True)
    result = SNAP.copy()
    ops.project(result, ops.authorize(SNAP))
    assert "private-account" not in str(result)
    assert result["workers"][0]["quota"]["hint"] == "pause"
    assert result["workers"][0]["quota_remaining_percent"] == 0
    assert not ops.client.writes


def test_proposal_loopback_requires_workbench_and_origin(ops, monkeypatch, tmp_path):
    monkeypatch.setattr("madk_core.web_read_api.load_build", lambda _: {"/": ("text/html", b"")})
    source = SimpleNamespace(management=ops, previous=SNAP, failed=False)
    with serve(
        cache_dir=tmp_path, web_dist=tmp_path, browser_session=True, project_source=source
    ) as demo:

        def submit(key, site="same-origin"):
            with closing(HTTPConnection("127.0.0.1", demo.port, timeout=5)) as conn:
                conn.request(
                    "POST",
                    "/v1/workbench/proposals",
                    json.dumps(PAUSE),
                    {
                        "Origin": f"http://127.0.0.1:{demo.port}",
                        "Sec-Fetch-Site": site,
                        "X-MADK-Session": key,
                        "Content-Type": "application/json",
                    },
                )
                return conn.getresponse().status

        for scope in ({}, {"reviews": True}, {"workbench": True}):
            assert demo.pairing.begin()
            req = demo.pairing.request()
            assert demo.pairing.confirm(req["code"], **scope)
            key = req["handle"]
            assert submit(key, "cross-site") == 400
            assert submit(key) == (202 if scope.get("workbench") else 403)
        demo.pairing.revoke()
        assert not ops.apply(lambda _: True)
        assert not ops.client.writes
