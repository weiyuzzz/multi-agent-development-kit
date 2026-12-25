"""Exercise the Windows file path on every platform, without real credentials."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_github_adapter import LEADER_CREDENTIAL, PROJECT_REPOSITORY, assignment_packet
from test_outcome_context import install, project
from test_supervised import pilot as pilot_fixture  # noqa: F401
from test_worker import fixture  # noqa: F401
from test_workspace import git

from madk_core import device, worker
from madk_core.worker_host import claim, flow, runner
from madk_core.worker_host import supervised as s


def structured(monkeypatch, files):
    def model(argv, root, out, timeout, prompt):
        assert argv[argv.index("--sandbox") + 1] == "read-only"
        assert argv[argv.index("--disable") + 1] == "hooks"
        assert (
            json.loads(Path(argv[argv.index("--output-schema") + 1]).read_text())
            == runner.FILE_SCHEMA
        )
        assert b"Do not write any files" in prompt
        events = [
            {"type": "thread.started"},
            {"type": "turn.started"},
            {
                "type": "item.completed",
                "item": {"type": "agent_message", "text": json.dumps({"files": files})},
            },
            {"type": "turn.completed"},
        ]
        out.write_text("".join(json.dumps(e) + "\n" for e in events))

    monkeypatch.setattr(runner, "HOST_WRITES", True)
    monkeypatch.setattr(runner.shutil, "which", lambda _: "codex")
    monkeypatch.setattr(runner, "_process", model)


def test_windows_output(tmp_path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    (work / "src").mkdir()
    (work / "src/api.py").write_text("old")
    before = s._tree(work)
    packet = assignment_packet()
    files = [{"path": name, "content": "# 你好\n"} for name in packet["scope"]]
    structured(monkeypatch, files)
    output = runner.develop(work, packet, 5)
    assert before == s._tree(work)
    s._host_write(work, before, packet["scope"], output)
    for name in packet["scope"]:
        assert (work / name).read_bytes() == "# 你好\n".encode()
        assert (work / name).stat().st_nlink == 1


@pytest.mark.parametrize(
    "bad", ["../x", "foo", "a.py", "A.py", "NUL.py", "a.py/child", ".git/config", "a.py:ads"]
)
def test_invalid_response_no_partial_write(tmp_path, bad):
    files = [{"path": "a.py", "content": "ok"}, {"path": bad, "content": "no"}]
    with pytest.raises(runner.Blocked):
        s._host_write(tmp_path, {}, ["a.py", bad] if bad != "foo" else ["a.py"], files)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "method,status,n",
    [
        ("GET", 0, 3),
        ("GET", 502, 3),
        ("GET", 401, 1),
        ("GET", 403, 1),
        ("GET", 429, 1),
        ("POST", 503, 1),
        ("PUT", 0, 1),
    ],
)
def test_read_budget(monkeypatch, method, status, n):
    client = device.GhClient()
    calls = []

    def request(*args, **kw):
        calls.append(1)
        if len(calls) < 3:
            raise device.GitHubApiError("sensitive", method=method, status_code=status)
        return {"ok": True}

    monkeypatch.setattr(client, "_request", request)
    monkeypatch.setattr(device.time, "sleep", lambda _: None)
    with device.resilient_reads():
        if n == 3:
            assert client.request_json(method, "/user") == {"ok": True}
        else:
            with pytest.raises(device.GitHubApiError):
                client.request_json(method, "/user")
    assert len(calls) == n


def offline():
    return device.ReadExhausted("private", method="GET", status_code=0)


def test_worker_offline_recovery(pilot_fixture, monkeypatch):  # noqa: F811
    api, approvals, run = pilot_fixture
    original = claim.inspect_once
    calls = []

    def inspect(*a):
        calls.append(1)
        if len(calls) == 1:
            raise offline()
        return original(*a)

    monkeypatch.setattr(claim, "inspect_once", inspect)
    monkeypatch.setattr(claim.time, "sleep", lambda _: None)
    code, rows, err = run("run", "--claim", "--rounds", "2")
    assert code == 0 and "offline" in err and "private" not in err
    assert len(rows) == 1 and rows[0]["status"] == "awaiting_confirmation"
    assert not approvals and not api.pulls


def test_leader_offline_recovery(pilot_fixture, monkeypatch):  # noqa: F811
    _, _, run = pilot_fixture
    original = flow.dispatch_watch.poll_once
    calls = []

    def poll(*a, **kw):
        calls.append(1)
        if len(calls) == 1:
            raise offline()
        return original(*a, **kw)

    monkeypatch.setattr(worker, "device_secret", lambda *a: LEADER_CREDENTIAL)
    monkeypatch.setattr(flow.dispatch_watch, "poll_once", poll)
    monkeypatch.setattr(flow.time, "sleep", lambda _: None)
    code, rows, err = run("watch", "--rounds", "3", leader=True)
    assert code == 0 and "offline" in err and "private" not in err
    assert [row["initial"] for row in rows] == [True, False]


def test_two_deliveries_same_worker(pilot_fixture, monkeypatch, tmp_path):  # noqa: F811
    api, approvals, run = pilot_fixture
    adapter = worker.GitHubProjectAdapter(api, PROJECT_REPOSITORY)
    packet = assignment_packet()
    second = packet | {
        "assignment_id": "asg_second",
        "branch": "feat/next",
        "issue_ref": "acme/business#13",
    }
    calls = []
    original = api.get_json
    post = api.post_json

    def pause(interval):
        calls.append(interval)
        if len(calls) == 1:
            return  # poll once while prior delivery still holds its lease
        assert len(calls) == 2
        event = adapter.read_events()[-1]["payload"]
        result = adapter.release_delivery(
            packet["assignment_id"],
            stopped_session=event["from_session_id"],
            checkpoint=event["checkpoint_commit"],
            actor_credential=LEADER_CREDENTIAL,
        )
        assert result["lease_released"]
        config = project()
        rules = config["policies"]["dispatch"]["outcomes"]
        rules[second["issue_ref"]] = dict(rules[packet["issue_ref"]])
        install(api, config)
        git(tmp_path, "--git-dir", str(api.remote), "branch", second["branch"], "main")
        api.pulls = []
        api.comments = []
        api.issue["number"] = 13
        api.branch_name = second["branch"]

        def read(path, *, params=None):
            path = path.replace("/issues/13", "/issues/12").replace(
                "feat%2Fissue-12-api-endpoint", "feat%2Fnext"
            )
            return original(path, params=params)

        monkeypatch.setattr(api, "get_json", read)
        monkeypatch.setattr(
            api,
            "post_json",
            lambda path, payload: post(path.replace("/issues/13", "/issues/12"), payload),
        )
        adapter.publish_assignment(second, actor_credential=LEADER_CREDENTIAL)

    monkeypatch.setattr(claim, "time", SimpleNamespace(sleep=pause))
    code, rows, err = run("run", "--interactive", "--tasks", "2", "--rounds", "4")
    assert code == 0, err
    assert [r.get("status") for r in rows if "status" in r] == [
        "awaiting_confirmation",
        "local_changes_ready_for_review",
        "waiting_for_next_assignment",
        "idle",
        "awaiting_confirmation",
        "local_changes_ready_for_review",
    ]
    assert approvals == ["execute", "deliver"] * 2
    reports = [r["delivery"]["report"] for r in rows if "delivery" in r]
    assert len({r["from_session_id"] for r in reports}) == 2
    assert [r["assignment_id"] for r in reports] == [
        packet["assignment_id"],
        second["assignment_id"],
    ]


@pytest.mark.parametrize(
    "verb,reason,count",
    [
        ("ls-remote", b"connection reset", 3),
        ("ls-remote", b"Authentication failed", 1),
        ("push", b"connection reset", 1),
        ("clone", b"early EOF", 1),
    ],
)
def test_git_read_recovery(monkeypatch, verb, reason, count):
    from madk_core import workspace

    calls = []

    def request(*a, **kw):
        calls.append(1)
        return SimpleNamespace(returncode=0 if len(calls) == 3 else 1, stderr=reason, stdout=b"ok")

    monkeypatch.setattr(workspace.subprocess, "run", request)
    monkeypatch.setattr(workspace.time, "sleep", lambda _: None)
    with device.resilient_reads():
        if count == 3:
            assert workspace._git(".", verb) == "ok"
        else:
            with pytest.raises(workspace.PolicyViolation):
                workspace._git(".", verb)
    assert len(calls) == count


def test_offline_startup_and_budget(pilot_fixture, monkeypatch):  # noqa: F811
    _, _, run = pilot_fixture
    original = worker.device_secret
    calls = []

    def identity(*a):
        calls.append(1)
        if len(calls) == 1:
            raise offline()
        return original(*a)

    monkeypatch.setattr(worker, "device_secret", identity)
    monkeypatch.setattr(flow, "time", SimpleNamespace(sleep=lambda _: None))
    code, rows, err = run("run", "--rounds", "2")
    assert code == 0 and rows[0]["status"] == "would_claim" and "Startup offline" in err
    assert run("run", "--claim", "--tasks", "2")[0] == 2
