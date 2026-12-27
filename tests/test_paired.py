import hashlib
from types import SimpleNamespace

import pytest
from test_github_adapter import PROJECT_REPOSITORY
from test_supervised import pilot  # noqa: F401
from test_worker import fixture  # noqa: F401

from madk_core.worker_host import paired as p
from madk_core.worker_host.runner import Blocked


@pytest.fixture
def pair(tmp_path):
    a, b = [p.local_key(tmp_path / name) for name in ("mac", "win")]
    folder = tmp_path / "sync"
    folder.mkdir()
    return p.Channel(folder, a, p.public(b), {"project": "demo"}), p.Channel(
        folder, b, p.public(a), {"project": "demo"}
    )


def test_signature(pair, monkeypatch):
    mac, win = pair
    message = win.send("request", {"action": "execute"})
    assert mac.read("request") == message
    assert win.read("request") is None
    mac.binding = {"project": "other"}
    assert mac.read("request") is None
    mac.binding = win.binding
    path = mac.path / "request.json"
    data = path.read_bytes()
    path.write_bytes(data.replace(b"execute", b"deliver"))
    assert mac.read("request") is None
    path.write_bytes(data)
    monkeypatch.setattr(p.time, "time", lambda: message["utc"] + 300)
    assert mac.read("request") is None


def test_replay(pair, monkeypatch):
    mac, win = pair
    old = win.send("request", {"action": "execute", "nonce": "old"})
    mac.send("approval", p.decision(old))

    def stop(_):
        raise TimeoutError

    monkeypatch.setattr(p.time, "sleep", stop)
    with pytest.raises(TimeoutError):
        p.ask(
            win,
            {"action": "execute", "assignment_id": "a"},
            {"acceptance_criteria": []},
            None,
            None,
        )
    assert mac.read("request") != old


def test_file_guard(tmp_path):
    (tmp_path / "a.py").write_bytes(b"x")
    with pytest.raises(Blocked):
        p.review_files(tmp_path, tmp_path / "root", {"a.py": "changed"})
    with pytest.raises(Blocked):
        p.review_files(tmp_path, tmp_path, {"a.py": hashlib.sha256(b"x").hexdigest()})


def test_pair_round_trip(pilot, pair, tmp_path, monkeypatch):  # noqa: F811
    api, local, run = pilot
    code, rows, err = run("resident", "--once")
    assert code == 0, err
    row = rows[-1]
    args = SimpleNamespace(
        project_repository=PROJECT_REPOSITORY,
        project_id="project-a",
        device="worker-a",
        leader="leader-a",
        business="acme/business",
        state_dir=tmp_path / "state",
        timeout=60,
    )
    mac, win = pair
    steps = []

    def respond(seconds):
        request = mac.read("request")
        if request and request["body"]["action"] in ("execute", "deliver"):
            body = request["body"]
            assert "workspace" not in body
            steps.append(body["action"])
            assert len(steps) <= 2
            if body["action"] == "deliver":
                assert "test_ok" in body["files"]["tests/test_api.py"]
            mac.send("approval", p.decision(request))

    monkeypatch.setattr(p.time, "sleep", respond)
    p.run_claim(args, win, row)
    assert steps == ["execute", "deliver"] and not local
    assert len(api.pulls) == 1 and mac.read("request")["body"]["action"] == "delivered"


def test_console_requires_explicit_approval(pair, monkeypatch):
    import io

    mac, win = pair
    msg = win.send("request", {"action": "execute", "nonce": "1234567890abcd"})
    terminal = io.StringIO()
    terminal.isatty = lambda: True
    monkeypatch.setattr(p.sys, "stdin", terminal)
    monkeypatch.setattr(p.sys, "stdout", terminal)
    args = SimpleNamespace(project_repository="org/test", project_id="demo", leader="leader")
    monkeypatch.setattr("builtins.input", lambda _: "DELIVER 1234567890")
    p.console(args, mac)
    assert win.read("approval") is None
    monkeypatch.setattr("builtins.input", lambda _: "RUN 1234567890")
    monkeypatch.setattr(p.worker, "device_secret", lambda *_: "fake")
    monkeypatch.setattr(
        p.worker,
        "GitHubProjectAdapter",
        lambda *_: SimpleNamespace(
            check_identity=lambda *_: {"is_leader": True, "project_id": "demo"}
        ),
    )

    def stop(_):
        raise KeyboardInterrupt

    monkeypatch.setattr(p.time, "sleep", stop)
    with pytest.raises(KeyboardInterrupt):
        p.console(args, mac)
    assert win.read("approval")["body"] == p.decision(msg)


def test_no_repeat_after_delivery(pair, monkeypatch, tmp_path):
    _, win = pair
    (tmp_path / "paired-lock").mkdir()
    calls = []
    args = SimpleNamespace(state_dir=tmp_path, project_repository="org/project", device="test")
    row = {"utc": 1, "status": "already_claimed", "assignment_id": "a"}
    monkeypatch.setattr(
        p.resident, "snapshot", lambda _: {"latest": row, "running": True, "stale": False}
    )
    monkeypatch.setattr(p, "run_claim", lambda *_: calls.append(1))
    ticks = iter([None, None])
    monkeypatch.setattr(p.time, "sleep", lambda _: next(ticks))
    with pytest.raises(StopIteration):
        p.serve(args, win)
    assert calls == [1]


def test_expired_preview_rechecked_only_before_work(pair, monkeypatch):
    _, win = pair
    attempts = []

    def stage(adapter, credential, args, *, paired):
        attempts.append(args.action)
        if len(attempts) == 1:
            raise p.ApprovalExpired
        if args.action == "deliver":
            raise TimeoutError

    monkeypatch.setattr(p.supervised, "stage", stage)
    monkeypatch.setattr(p.worker, "device_secret", lambda *_: "fake")
    monkeypatch.setattr(p.time, "sleep", lambda _: None)
    args = SimpleNamespace(project_repository="org/test", business="org/app", device="worker")
    with pytest.raises(TimeoutError):
        p.run_claim(args, win, {"assignment_id": "a", "issue_ref": "org/app#5"})
    assert attempts == ["execute", "execute", "deliver"]
