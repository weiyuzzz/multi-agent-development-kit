"""No live credentials, services or system settings in this suite."""

import json
import os
import plistlib
import runpy
import sqlite3
from contextlib import closing
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

import jsonschema
import pytest
from test_github_adapter import LEADER_CREDENTIAL
from test_supervised import pilot  # noqa: F401
from test_worker import fixture  # noqa: F401

from madk_core import worker
from madk_core.errors import PolicyViolation
from madk_core.worker_host import resident as r


def test_claim_restart_without_execution(pilot):  # noqa: F811
    api, approvals, run = pilot
    for status in ("awaiting_confirmation", "already_claimed"):
        code, rows, err = run("resident", "--once")
        assert code == 0, err
        jsonschema.validate(
            rows[0],
            json.loads(
                (Path(__file__).parents[1] / "docs/resident-status.schema.json").read_text()
            ),
        )
        assert rows[0]["status"] == status and not rows[0]["execution_authorized"]
    code, rows, err = run("resident", "--status")
    assert code == 2 and rows[0]["stale"] and not rows[0]["running"]
    assert not approvals and not api.pulls


def test_leader_restart(pilot, monkeypatch):  # noqa: F811
    _, _, run = pilot
    assert run("run", "--interactive")[0] == 0
    monkeypatch.setattr(worker, "device_secret", lambda *args: LEADER_CREDENTIAL)
    for count in (1, 0):
        code, rows, err = run("resident", "--once", leader=True)
        assert code == 0, err
        jsonschema.validate(
            rows[0],
            json.loads(
                (Path(__file__).parents[1] / "docs/resident-status.schema.json").read_text()
            ),
        )
        assert rows[0]["received"] == count
    assert len(run("resident", "--status", leader=True)[1][0]["recent_notifications"]) == 1


def test_inbox_replay_before_cursor_commit():
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(r.SCHEMA)
        msg = {"role": "leader", "truncated": 0, "notifications": [{"assignment_id": "abc"}]}
        r._inbox(db, msg)
        r._inbox(db, msg)
        with pytest.raises(PolicyViolation):
            r._inbox(db, dict(msg, truncated=1))
        assert db.execute("SELECT count(*) FROM inbox").fetchone()[0] == 1
        for i in range(301):
            r._record(db, {"cycle": i})
        assert db.execute("SELECT count(*) FROM history").fetchone()[0] == 256


def test_singleton(tmp_path):
    with (
        r._exclusive(tmp_path),
        pytest.raises(PolicyViolation, match="already running"),
        r._exclusive(tmp_path),
    ):
        pytest.fail()
    with r._exclusive(tmp_path):
        pass


@pytest.mark.parametrize(
    ("wall", "mono", "gap"), [(190, 10, True), (190, 190, True), (-50, 1, True), (5, 5, False)]
)
def test_resume_without_waiting_a_full_interval(wall, mono, gap, monkeypatch):
    w = iter([0, wall])
    m = iter([0, mono])
    monkeypatch.setattr(r, "time", SimpleNamespace(time=lambda: next(w), monotonic=lambda: next(m)))
    assert r._wait(180 if gap else 5) == gap


def test_probe_restores_environment_and_never_claims(pilot, monkeypatch, tmp_path):  # noqa: F811
    api, approvals, run = pilot
    monkeypatch.setenv("HTTPS_PROXY", "original")

    def isolated(*a):
        if os.environ["HTTPS_PROXY"] != "original":
            raise r.ReadExhausted("unprintable", status_code=0, method="GET")
        return original(*a)

    original = worker.device_secret
    monkeypatch.setattr(worker, "device_secret", isolated)
    monkeypatch.setattr(r.socket, "socket", lambda: FakeSocket())
    code, rows, err = run("resident", "--probe")
    assert code == 0, err
    assert [x["status"] for x in rows] == ["offline", "would_claim"]
    assert rows[0]["started"] == rows[1]["started"]
    assert rows[1]["dry_run"] and not approvals and not api.pulls
    assert not (tmp_path / "state").exists() and os.environ["HTTPS_PROXY"] == "original"


class FakeSocket:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def bind(self, *a):
        pass

    def getsockname(self):
        return "127.0.0.1", 1


def test_offline_last_success_and_blocked(tmp_path, monkeypatch, capsys):
    args = SimpleNamespace(
        command="leader",
        state_dir=tmp_path,
        interval=120,
        once=True,
        probe=False,
        status=False,
        project_repository="example/project",
        device="leader-a",
    )
    monkeypatch.setattr(r, "_poll", lambda *a: {"status": "watching"})
    assert r.run(args) == 0
    last = json.loads(capsys.readouterr().out)["last_success"]
    for exc, status in [
        (r.ReadExhausted("private"), "offline"),
        (PolicyViolation("private"), "blocked"),
    ]:

        def fail(*a, error=exc):
            raise error

        monkeypatch.setattr(r, "_poll", fail)
        assert r.run(args) == 2
        raw = capsys.readouterr().out
        row = json.loads(raw)
        assert row["status"] == status and row["last_success"] == last and "private" not in raw


def test_launch_agent_arguments():
    script = Path(__file__).parents[1] / "scripts/resident/launch_agent.py"
    spec = runpy.run_path(str(script))["agent"](
        PurePosixPath("/x y/bin/python"),
        PurePosixPath("/bin/gh"),
        "a/b",
        "agent",
        PurePosixPath("/private state"),
    )
    assert plistlib.loads(plistlib.dumps(spec)) == spec
    assert spec["ProgramArguments"][0] == "/x y/bin/python"
    assert spec["EnvironmentVariables"]["PATH"].startswith("/bin:")
    assert (
        spec["KeepAlive"] and spec["RunAtLoad"] and spec["ProgramArguments"][-1] == "/private state"
    )
    assert "leader" in spec["ProgramArguments"] and "--confirm" not in spec["ProgramArguments"]


def test_resident_refuses_executor_flags(pilot):  # noqa: F811
    _, approvals, run = pilot
    for option in ("--interactive", "--confirm", "--tasks"):
        with pytest.raises(SystemExit):
            run("resident", option)
    assert not approvals


def test_background_gh_console_isolation(monkeypatch):
    import subprocess

    calls = []

    def fake_run(command, **kwargs):
        assert command[:2] == ["gh", "api"]
        assert kwargs["capture_output"] and kwargs["input"] == b""
        calls.append(kwargs["creationflags"])
        return SimpleNamespace(stdout=b"HTTP/2.0 200 OK\r\n\r\n{}", returncode=0)

    def adapter(client, repo):
        client.get_json("/user")
        return client

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    monkeypatch.setattr(worker, "GitHubProjectAdapter", adapter)
    monkeypatch.setattr(worker, "device_secret", lambda *_: None)
    monkeypatch.setattr(r.claim, "inspect_once", lambda *_: {})
    args = SimpleNamespace(
        command="worker",
        project_repository="org/project",
        device="worker",
        probe=False,
        state_dir=None,
    )
    r._poll(args, None)
    worker.GhClient().get_json("/user")
    monkeypatch.delattr(subprocess, "CREATE_NO_WINDOW")
    r._poll(args, None)
    assert calls == [0x08000000, 0, 0]
