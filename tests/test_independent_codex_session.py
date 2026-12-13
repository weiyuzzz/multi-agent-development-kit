"""Exercise the real command fence with a bounded, synthetic app-server double."""

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest

from madk_core import codex_session as pilot
from madk_core.codex_session.__main__ import demo
from madk_core.session_control import Command, Target

TARGET = Target("p", "a", "job", "s")
NOTE = Command(TARGET, "one", "direct", "append", "tests")


class Stub:
    def __init__(self, root):
        self.root = root
        self.calls = []
        self.fail = False
        self.drift = False

    def call(self, method, params):
        self.calls.append(method)
        if self.fail:
            raise RuntimeError("lost reply")
        if method in {"thread/start", "thread/resume"}:
            assert params["sandbox"] == "read-only"
            assert params["approvalPolicy"] == "never"
            assert Path(params["cwd"]) == self.root / "workspace"
            key = params.get("threadId", str(uuid4()))
            self.thread = {
                "cwd": params["cwd"],
                "id": key,
                "path": str(self.root / "home" / key),
                "status": {"type": "idle"},
            }
            return {
                "thread": self.thread,
                "cwd": params["cwd"],
                "sandbox": {"type": "readOnly"},
                "approvalPolicy": "never",
            }
        assert params["threadId"] == self.thread["id"]
        if method == "thread/read":
            return {"thread": self.thread | {"id": "wrong"} if self.drift else self.thread}
        assert method == "thread/inject_items"
        (item,) = params["items"]
        assert item["role"] == "user"
        with Path(self.thread["path"]).open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"payload": item}) + "\n")
        return {}


@pytest.fixture
def servers(monkeypatch):
    opened = []

    @contextmanager
    def connect(root):
        server = Stub(root)
        opened.append(server)
        yield server

    monkeypatch.setattr(pilot, "connect", connect)
    return opened


def test_two_process_bindings_and_redacted_demo(servers, capsys):
    demo()
    a, b, resumed = servers
    assert a.root != b.root
    assert a.thread["id"] != b.thread["id"]
    assert resumed.thread == a.thread
    assert resumed.calls[0] == "thread/resume"
    assert "thread/inject_items" not in resumed.calls
    output = capsys.readouterr().out
    assert str(a.root) not in output and a.thread["id"] not in output
    assert all(text not in output for text in pilot.NOTES.values())
    rows = list(map(json.loads, output.splitlines()))
    assert rows[0]["leader"] == "failed" and rows[1]["leader"] == "synced"
    assert rows[2]["session_state"] == "pause_requested"
    assert rows[3]["session_state"] == "unknown"
    assert rows[4]["note_counts"] == [[1, 0], [0, 1]]
    assert rows[5]["session_state"] == "paused"
    assert rows[6]["session_state"] == "running"


def test_target_approval_and_pause_gates(tmp_path, servers):
    with pilot.session(tmp_path, TARGET) as task:
        with pytest.raises(ValueError):
            task.issue(replace(NOTE, target=replace(TARGET, session_id="wrong")))
        with pytest.raises(ValueError):
            task.issue(replace(NOTE, message="not a synthetic label"))
        for action in ("expand_scope", "high_risk", "change_permissions"):
            cmd = Command(TARGET, action, "direct", action)
            assert task.issue(cmd).worker == "awaiting_approval"
            assert task.deliver(cmd).worker == "awaiting_approval"
            assert task.deny(cmd).worker == "rejected"
        pause = Command(TARGET, "p", "leader", "pause")
        task.issue(pause)
        task.deliver(pause, lose_receipt=True)
        with pytest.raises(ValueError):
            task.issue(NOTE)
        assert task.reconcile(pause).worker == "confirmed"
        assert task.issue(NOTE).worker == "rejected"
        assert task.deliver(NOTE).worker == "rejected"
        with pytest.raises(ValueError):
            task.issue(replace(NOTE, channel="leader"))
        assert servers[0].calls.count("thread/inject_items") == 1


@pytest.mark.parametrize("fault", ["fail", "drift"])
def test_uncertain_delivery_never_replayed(tmp_path, servers, fault):
    with pilot.session(tmp_path, TARGET) as task:
        task.issue(NOTE)
        setattr(servers[0], fault, True)
        with pytest.raises(RuntimeError):
            task.deliver(NOTE)
        assert task.summary(NOTE)["worker"] == "unknown"
    with pilot.session(tmp_path, TARGET, reopen=True) as task:
        assert task.deliver(NOTE).worker == "unknown"
        assert task.reconcile(NOTE).worker == "unknown"
        assert "thread/inject_items" not in servers[-1].calls


def test_exclusive_reopen_and_identity_match(tmp_path, servers):
    with (
        pilot.session(tmp_path, TARGET),
        pytest.raises(sqlite3.OperationalError),
        pilot.session(tmp_path, TARGET, reopen=True),
    ):
        pytest.fail("duplicate session opened")
    with pytest.raises(FileExistsError), pilot.session(tmp_path, TARGET):
        pytest.fail("replaced existing session")
    with (
        pytest.raises(ValueError),
        pilot.session(tmp_path, replace(TARGET, agent_id="b"), reopen=True),
    ):
        pytest.fail("wrong worker")
    assert len(servers) == 1


@pytest.mark.live
def test_opt_in_local_codex(capsys):
    import os

    if os.environ.get("MADK_LOCAL_CODEX_PILOT") != "1":
        pytest.skip("explicit local Codex App Server opt-in required")
    demo()
    assert '"independent_threads": true' in capsys.readouterr().out


def test_sync_survives_reopen_without_reinjecting(tmp_path, servers):
    with pilot.session(tmp_path, TARGET) as task:
        task.issue(NOTE, leader_online=False)
        task.deliver(NOTE)
        assert task.leader_summary(NOTE) is None
    with pytest.raises(RuntimeError, match="closed"):
        task.retry_sync(NOTE)
    with pilot.session(tmp_path, TARGET, reopen=True) as reopened:
        assert reopened.retry_sync(NOTE).attempts == 2
        assert reopened.retry_sync(NOTE).attempts == 2
        assert reopened.leader_summary(NOTE)["worker"] == "confirmed"
        reopened.deliver(NOTE)
        assert "thread/inject_items" not in servers[-1].calls
