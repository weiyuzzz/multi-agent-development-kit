"""Exercise the foreground CLI without using an installed gh or an operator account."""

import json
import os
import subprocess
import sys
import time

import jsonschema
import pytest
from test_pull import ALPHA, BETA, ROOT, ReadOnly

from madk_core import device
from madk_core.registry_sync import RegistrySync, pull
from madk_core.registry_sync.__main__ import main


def args(root, command="watch", *extra):
    return [
        "--state-dir",
        str(root),
        command,
        "--github-user-id",
        "99",
        "--source",
        *ALPHA,
        "--source",
        *BETA,
        *extra,
    ]


@pytest.fixture
def client(monkeypatch):
    fake = ReadOnly()
    monkeypatch.setattr(device, "GhClient", lambda: fake)
    return fake


class Tracked(ReadOnly):
    """Like the wire API, changed file contents require a different commit."""

    def __init__(self):
        super().__init__()
        self.calls = []
        self.heads = {"org/alpha": "a" * 40, "org/beta": "a" * 40}

    def get_json(self, path):
        self.calls.append(path)
        if path.endswith("/commits/HEAD"):
            repo = path[7:].split("/commits/")[0]
            if repo == "org/alpha" and self.offline:
                raise OSError("offline")
            return {"sha": self.heads[repo]}
        return super().get_json(path)

    def get_contents(self, repo, path, *, ref):
        self.calls.append(repo)
        assert ref == self.heads[repo]
        return super().get_contents(repo, path, ref="a" * 40)


def test_watch_reuses_only_the_same_commit(tmp_path, monkeypatch, capsys):
    client = Tracked()
    monkeypatch.setattr(device, "GhClient", lambda: client)
    rounds = []

    def advance(_):
        rounds.append(client.calls.copy())
        client.calls.clear()
        if len(rounds) == 2:
            client.heads["org/alpha"] = "b" * 40

    monkeypatch.setattr(time, "sleep", advance)
    assert main(args(tmp_path, "watch", "--rounds", "3")) == 0
    reports = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert reports[0] == reports[1]
    assert reports[2]["projects"][0]["revision"] == "b" * 40
    assert [r["events"] for r in reports[1]["projects"]] == [7, 7]
    for calls in [*rounds, client.calls]:
        assert calls.count("/user") == 4
        for _, repo, _ in (ALPHA, BETA):
            assert calls.count("/repos/" + repo) == 2
            assert calls.count(f"/repos/{repo}/commits/HEAD") == 2
    assert len(rounds[0]) == 22
    assert len(rounds[1]) == 12
    assert client.calls.count("org/alpha") == 5
    assert client.calls.count("org/beta") == 0
    for command in ("pull", "watch"):
        client.calls.clear()
        assert main(args(tmp_path, command, *(["--rounds", "1"] if command == "watch" else []))) == 0
        assert len(client.calls) == 22


@pytest.mark.parametrize("failure", ["user", "id", "private", "tip"])
def test_watch_drops_history_after_failed_recheck(tmp_path, monkeypatch, capsys, failure):
    client = Tracked()
    monkeypatch.setattr(device, "GhClient", lambda: client)
    original = client.get_json
    rounds = []

    def change(path):
        result = original(path)
        if len(rounds) == 1 and client.calls.count(path) == 2:
            if failure == "user" and path == "/user":
                return {"id": 101}
            if failure == "tip" and path == "/repos/org/alpha/commits/HEAD":
                return {"sha": "c" * 40}
            if path == "/repos/org/alpha" and failure in ("id", "private"):
                result[failure] = 200 if failure == "id" else False
        return result

    def wait(_):
        rounds.append(client.calls.copy())
        client.calls.clear()
        if len(rounds) == 2:
            report = RegistrySync(tmp_path).report("alpha")
            assert report["sync"]["status"] == "offline"
            assert len(report["usage"]["active_usage"]) == 1

    monkeypatch.setattr(client, "get_json", change)
    monkeypatch.setattr(time, "sleep", wait)
    assert main(args(tmp_path, "watch", "--rounds", "3")) == 1
    reports = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert reports[1]["projects"][0]["status"] == "unavailable"
    assert reports[2] == reports[0]
    assert "org/alpha" not in rounds[1]
    assert client.calls.count("org/alpha") == 5
    assert "org/beta" not in client.calls


def test_watch_refreshes_time_without_clearing_assignment_review(
    tmp_path, monkeypatch, capsys
):
    client = Tracked()
    events = client.data["alpha"]
    events[2] = json.dumps(dict(json.loads(events[2]), event_type="assignment.created"))
    monkeypatch.setattr(device, "GhClient", lambda: client)
    stamps = ["2027-01-01T10:00:00.000000Z", "2027-01-01T10:03:00.000000Z"]
    now = stamps[0]
    monkeypatch.setattr(pull, "utc_now", lambda: now)

    def wait(_):
        nonlocal now
        client.calls.clear()
        now = stamps[1]

    monkeypatch.setattr(time, "sleep", wait)
    assert main(args(tmp_path, "watch", "--rounds", "2")) == 1
    assert "org/alpha" not in client.calls
    reports = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert reports[0] == reports[1]
    assert reports[1]["projects"][0]["status"] == "review_assignments"
    source = RegistrySync(tmp_path).report("alpha", generated_at=now)["sync"]
    assert source["last_synced_at"] == now
    assert source["cursor"] == 7


def test_watch_budget_falls_back_to_full_reads(tmp_path, monkeypatch):
    client = Tracked()
    monkeypatch.setattr(pull, "_HISTORY_BYTES", 1)
    reports = pull.watch(RegistrySync(tmp_path), client, 99, [ALPHA, BETA])
    first = next(reports)
    client.calls.clear()
    assert next(reports) == first
    assert len(client.calls) == 22


@pytest.mark.parametrize("problem", ["short", "conflict"])
def test_watch_rejects_rewritten_history_and_rereads_after_failure(tmp_path, problem):
    client = Tracked()
    sync = RegistrySync(tmp_path)
    reports = pull.watch(sync, client, 99, [ALPHA, BETA])
    first = next(reports)
    client.heads["org/alpha"] = "b" * 40
    if problem == "short":
        client.data["alpha"].pop()
    else:
        event = json.loads(client.data["alpha"][0])
        client.data["alpha"][0] = json.dumps(dict(event, event_id="replacement"))
    assert next(reports)["projects"][0]["status"] == "unavailable"
    assert sync.report("alpha")["sync"]["status"] == "offline"
    assert len(sync.report("alpha")["usage"]["active_usage"]) == 1
    client.calls.clear()
    client.data = ReadOnly().data
    client.heads["org/alpha"] = "a" * 40
    assert next(reports) == first
    assert client.calls.count("org/alpha") == 5
    assert "org/beta" not in client.calls


def test_reconnect_advances_only_the_available_project(tmp_path, monkeypatch, capsys):
    client = Tracked()
    monkeypatch.setattr(device, "GhClient", lambda: client)
    alpha, beta = client.data["alpha"], client.data["beta"]
    client.data = {"alpha": alpha[:5], "beta": beta[:-1]}
    pauses = []
    rows = []

    def wait(delay):
        pauses.append(delay)
        rows.append(json.loads(capsys.readouterr().out))
        sync = RegistrySync(tmp_path)
        report = sync.report("alpha")
        assert report["sync"]["cursor"] == 5
        assert len(report["usage"]["active_usage"]) == 1
        if len(pauses) == 1:
            client.offline = True
            client.heads = {repo: "b" * 40 for repo in client.heads}
            client.data = {"alpha": alpha, "beta": beta}
        else:
            assert report["sync"]["status"] == "offline"
            assert sync.report("beta")["sync"]["cursor"] == len(beta)
            client.offline = False

    monkeypatch.setattr(time, "sleep", wait)
    assert main(args(tmp_path, "watch", "--rounds", "3", "--interval-seconds", "90")) == 1
    assert pauses == [90, 90]
    rows.append(json.loads(capsys.readouterr().out))
    schema = json.loads((ROOT / "schemas/registry-pull.schema.json").read_text())
    for row in rows:
        jsonschema.validate(row, schema)
        assert "org/" not in json.dumps(row)
        assert "private" not in json.dumps(row)
    assert [r["projects"][0]["status"] for r in rows] == ["imported", "unavailable", "imported"]
    assert rows[1]["projects"][1]["events"] == len(beta)
    assert rows[2]["projects"][0]["events"] == len(alpha)
    assert main(args(tmp_path, "pull")) == 0
    assert json.loads(capsys.readouterr().out) == rows[-1]
    assert len(RegistrySync(tmp_path).report("alpha")["usage"]["active_usage"]) == 1


def test_changed_user_stops_before_reading_any_repository(tmp_path, client, monkeypatch, capsys):
    paths = []
    original = client.get_json

    def read(path):
        paths.append(path)
        return original(path)

    def switch(delay):
        paths.clear()
        client.user = 101

    monkeypatch.setattr(client, "get_json", read)
    monkeypatch.setattr(time, "sleep", switch)
    assert main(args(tmp_path, "watch", "--rounds", "2")) == 1
    assert paths == ["/user", "/user"]
    last = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert all(p["status"] == "unavailable" and p["revision"] is None for p in last["projects"])
    assert RegistrySync(tmp_path).report("alpha")["sync"]["status"] == "offline"


def test_interrupt_is_clean_and_assignments_still_need_review(
    tmp_path, client, monkeypatch, capsys
):
    events = client.data["alpha"]
    events[2] = json.dumps(dict(json.loads(events[2]), event_type="assignment.created"))

    def interrupt(delay):
        assert delay == 300
        raise KeyboardInterrupt

    monkeypatch.setattr(time, "sleep", interrupt)
    assert main(args(tmp_path)) == 130
    assert main(args(tmp_path, "watch", "--rounds", "1")) == 1
    output = capsys.readouterr()
    assert not output.err
    rows = [json.loads(line) for line in output.out.splitlines()]
    assert len(rows) == 2 and rows[0] == rows[1]
    assert rows[0]["projects"][0]["status"] == "review_assignments"


@pytest.mark.parametrize(
    "option",
    [
        ("--rounds", "0"),
        ("--rounds", "-1"),
        ("--interval-seconds", "0"),
        ("--interval-seconds", "59"),
        ("--interval-seconds", "86401"),
    ],
)
def test_invalid_timing_before_network_or_state(tmp_path, client, option):
    with pytest.raises(SystemExit) as error:
        main(args(tmp_path / "new", "watch", *option))
    assert error.value.code == 2 and not (tmp_path / "new").exists()
    assert not client.reads


def test_local_error_stops_before_another_read(tmp_path, client, monkeypatch, capsys):
    def failed(*args):
        raise OSError("private path")

    monkeypatch.setattr(RegistrySync, "recover", failed)
    monkeypatch.setattr(time, "sleep", lambda delay: pytest.fail("unexpected retry"))
    with pytest.raises(SystemExit) as error:
        main(args(tmp_path))
    assert error.value.code == 1
    output = capsys.readouterr()
    assert not output.out and "private path" not in output.err
    assert not client.reads


def test_head_rechecked_after_sleep(tmp_path, client, monkeypatch, capsys):
    original = client.get_json
    heads = iter(["a", "b"])

    def moved(path):
        if path.endswith("/alpha/commits/HEAD"):
            return {"sha": next(heads) * 40}
        return original(path)

    def move(delay):
        monkeypatch.setattr(client, "get_json", moved)

    monkeypatch.setattr(time, "sleep", move)
    assert main(args(tmp_path, "watch", "--rounds", "2")) == 1
    rows = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [row["projects"][0]["status"] for row in rows] == ["imported", "unavailable"]
    assert rows[1]["projects"][1]["status"] == "imported"
    assert RegistrySync(tmp_path).report("alpha")["sync"]["cursor"] == 7


def test_process_exclusion_and_restart(tmp_path, client, capsys):
    # Use a separate Python process and the normal CLI, with the wire client substituted.
    # Check that a complete report is available while the process is still running.
    child = """
import sys
from test_pull import ReadOnly
from madk_core import device
from madk_core.registry_sync.__main__ import main
device.GhClient = ReadOnly
sys.exit(main(sys.argv[1:]))
"""
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join(str(ROOT / p) for p in ("src", "tests/registry_sync")),
    }
    log = tmp_path / "first.jsonl"
    with (
        log.open("wb") as out,
        subprocess.Popen(
            [sys.executable, "-c", child, *args(tmp_path)],
            cwd=tmp_path,
            env=env,
            stdout=out,
            stderr=subprocess.PIPE,
        ) as proc,
    ):
        try:
            deadline = time.monotonic() + 30
            while not log.stat().st_size and time.monotonic() < deadline:
                assert proc.poll() is None
                time.sleep(0.05)
            assert log.stat().st_size
            assert RegistrySync(tmp_path).report("alpha")["sync"]["cursor"] == 7
            for mode in ("watch", "pull"):
                with pytest.raises(SystemExit) as error:
                    main(args(tmp_path, mode))
                assert error.value.code == 1
                output = capsys.readouterr()
                assert not output.out and "already running" in output.err
                assert str(tmp_path) not in output.err
            assert not client.reads
        finally:
            proc.kill()
            _, stderr = proc.communicate(timeout=15)
    assert not stderr
    assert main(args(tmp_path, "watch", "--rounds", "1")) == 0
    assert json.loads(log.read_bytes()) == json.loads(capsys.readouterr().out)
    assert len(RegistrySync(tmp_path).report("alpha")["usage"]["active_usage"]) == 1
