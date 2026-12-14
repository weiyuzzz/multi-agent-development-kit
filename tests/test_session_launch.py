"""Exercise the real claim and CLI gates with synthetic GitHub evidence."""

import json
import os
from copy import deepcopy
from io import StringIO
from pathlib import Path

import pytest
import test_auto_claim
import test_independent_codex_session
from test_auto_claim import KEY, publish
from test_github_adapter import PROJECT_REPOSITORY, WORKER_CREDENTIAL, assignment_packet
from test_outcome_context import install, project

from madk_core.cli import main
from madk_core.codex_session import launch
from madk_core.worker_host.store import HostControl, StateStore

adapter = test_auto_claim.adapter
servers = test_independent_codex_session.servers
ID = assignment_packet()["assignment_id"]
ARGS = [
    "github",
    "launch-session",
    "--project-repository",
    PROJECT_REPOSITORY,
    "--assignment-id",
    ID,
]


@pytest.fixture
def claimed(adapter, tmp_path, capsys):
    publish(adapter, internal_note="untrusted-private")
    state = ["--state-dir", str(tmp_path)]
    assert main([*test_auto_claim.ARGS, *state, "--claim"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "awaiting_confirmation"
    return [*ARGS, *state, "--launch", "--heartbeats", "2"]


def output(capsys, tmp_path):
    out, err = capsys.readouterr()
    for value in (WORKER_CREDENTIAL, "synthetic", "untrusted-private", str(tmp_path), "endpoint"):
        assert value not in out + err
    rows = [json.loads(line) for line in out.splitlines()]
    assert all(not r["execution_authorized"] and not r["lease_released"] for r in rows)
    return rows


def test_preview_no_side_effects(adapter, tmp_path, servers, capsys):
    publish(adapter)
    for flags in ([], ["--dry-run"]):
        assert main([*ARGS, *flags, "--state-dir", str(tmp_path)]) == 0
        (row,) = output(capsys, tmp_path)
        assert row["status"] == "preview" and row["dry_run"] and row["human_confirmation_required"]
    assert main([*ARGS, "--launch", "--state-dir", str(tmp_path)]) == 2
    assert not list(tmp_path.iterdir()) and not servers


@pytest.mark.parametrize(
    "reply,tty,approved",
    [
        ("", True, False),
        ("yes", True, False),
        ("LAUNCH other abc", True, False),
        (f"LAUNCH {ID} abc", False, False),
        (f"LAUNCH {ID} abc", True, True),
    ],
)
def test_confirmation(monkeypatch, reply, tty, approved):
    stream = StringIO(reply + "\n")
    monkeypatch.setattr(stream, "isatty", lambda: tty)
    monkeypatch.setattr(launch.sys, "stdin", stream)
    monkeypatch.setattr(launch.sys.stderr, "isatty", lambda: True)
    monkeypatch.setattr(launch.secrets, "token_hex", lambda _: "abc")
    assert launch._confirm(assignment_packet(), "worker-a") is approved


def test_decline_then_confirm_once(servers, adapter, claimed, capsys, tmp_path, monkeypatch):
    before = deepcopy((adapter.client.files, adapter.client.comments))
    monkeypatch.setattr(launch, "_confirm", lambda *_: False)
    assert main(claimed) == 2
    assert output(capsys, tmp_path)[0]["status"] == "declined"
    assert not servers
    monkeypatch.setattr(launch, "_confirm", lambda *_: True)
    monkeypatch.setattr(launch.time, "sleep", lambda _: None)
    assert main(claimed) == 0
    rows = output(capsys, tmp_path)
    assert [row["status"] for row in rows] == ["heartbeat", "heartbeat", "stopped"]
    assert [row["sequence"] for row in rows[:-1]] == [1, 2]
    assert rows[-1]["heartbeats"] == 2 and len({row["local_session"] for row in rows}) == 1
    (server,) = servers
    assert "turn/start" not in server.calls
    items = Path(server.thread["path"]).read_text(encoding="utf-8").splitlines()
    assert len(items) == 2
    text = json.loads(items[-1])["payload"]["content"][0]["text"]
    assert len(text.encode()) == rows[-1]["context_bytes"] <= launch.MAX_BYTES
    assert json.loads(text)["task"]["assignment_id"] == ID
    assert "untrusted-private" not in text and WORKER_CREDENTIAL not in text
    assert main(claimed) == 2
    assert len(servers) == 1 and before == (adapter.client.files, adapter.client.comments)


@pytest.mark.parametrize("fault", ["pause", "remote", "missing", "digest", "history", "id", "busy"])
def test_recheck_before_start(fault, adapter, claimed, tmp_path, servers, monkeypatch):
    store = StateStore(tmp_path)

    def confirm(*_):
        if fault == "pause":
            HostControl(store, *KEY).request("pause")
        elif fault == "remote":
            install(adapter.client, project(state="blocked"))
        elif fault in ("missing", "digest", "history"):
            with store.write() as db:
                if fault == "missing":
                    db.execute("DELETE FROM github_claims_v1")
                else:
                    db.execute(f"UPDATE github_claims_v1 SET {fault}='changed'")
        return True

    monkeypatch.setattr(launch, "_confirm", confirm)
    if fault == "id":
        claimed[claimed.index(ID)] = "another"
    if fault == "busy":
        with store.host_lock(*KEY):
            assert main(claimed) == 2
    else:
        assert main(claimed) == 2
    assert not servers


@pytest.mark.parametrize("value", ["界" * 2100, WORKER_CREDENTIAL, "synthetic"])
def test_oversize_or_private_context(adapter, servers, value, capsys, tmp_path):
    publish(adapter, tests=[value])
    assert main(ARGS) == 2
    assert not output(capsys, tmp_path) and not servers


def test_lost_heartbeat_is_unknown_and_not_retried(claimed, servers, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(launch, "_confirm", lambda *_: True)
    monkeypatch.setattr(launch.time, "sleep", lambda _: setattr(servers[0], "drift", True))
    assert main(claimed) == 2
    rows = output(capsys, tmp_path)
    assert [r["status"] for r in rows] == ["heartbeat", "unknown"]
    assert rows[-1]["heartbeats"] == 1
    assert main(claimed) == 2 and len(servers) == 1


@pytest.mark.live
def test_local_server_synthetic_packet(claimed, tmp_path, monkeypatch, capsys):
    if os.environ.get("MADK_LOCAL_CODEX_PILOT") != "1":
        pytest.skip("explicit local Codex App Server opt-in required")
    # Only the synthetic fixture is approved. No production GitHub connection or model turn.
    monkeypatch.setattr(launch, "_confirm", lambda *_: True)
    assert main(claimed) == 0
    rows = output(capsys, tmp_path)
    assert [r["status"] for r in rows] == ["heartbeat", "heartbeat", "stopped"]


@pytest.mark.parametrize(
    "args",
    [
        ["--heartbeats", "0"],
        ["--heartbeats", "61"],
        ["--project-branch", "pinned"],
        ["--api-url", "https://example.invalid"],
    ],
)
def test_restrict_options(adapter, servers, args):
    assert main(ARGS + args) == 2
    assert not servers


def test_launch_flag_cannot_be_abbreviated_or_combined(adapter, servers):
    for flags in (["--lau"], ["--dry-run", "--launch"]):
        with pytest.raises(SystemExit):
            main(ARGS + flags)
    assert not servers


def test_injection_failure_never_reports_stopped(servers, claimed, monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(launch, "_confirm", lambda *_: True)
    original = test_independent_codex_session.Stub.call

    def fail_packet(self, method, params):
        if method == "thread/inject_items" and "thread/inject_items" in self.calls:
            raise RuntimeError("untrusted-private")
        return original(self, method, params)

    monkeypatch.setattr(test_independent_codex_session.Stub, "call", fail_packet)
    assert main(claimed) == 2
    (report,) = output(capsys, tmp_path)
    assert report["status"] == "unknown" and report["heartbeats"] == 0


def test_confirmation_cannot_replay_previous_challenge(monkeypatch):
    stream = StringIO(f"LAUNCH {ID} first\n" * 2)
    monkeypatch.setattr(stream, "isatty", lambda: True)
    monkeypatch.setattr(launch.sys, "stdin", stream)
    monkeypatch.setattr(launch.sys.stderr, "isatty", lambda: True)
    codes = iter(["first", "second"])
    monkeypatch.setattr(launch.secrets, "token_hex", lambda _: next(codes))
    assert launch._confirm(assignment_packet(), "worker-a")
    assert not launch._confirm(assignment_packet(), "worker-a")


@pytest.mark.parametrize("kind", ["assignment.created", "assignment.handed_off"])
def test_unrelated_append_uses_fresh_context(kind, claimed, servers, monkeypatch):
    snapshot = launch._snapshot
    confirmed = False

    def confirm(*_):
        nonlocal confirmed
        confirmed = True
        return True

    def updated(*args):
        revision, key, status, packet, events = snapshot(*args)
        if confirmed:
            events.append({"event_type": kind, "aggregate_id": "asg_other"})
            revision = "b" * 40
        return revision, key, status, packet, events

    monkeypatch.setattr(launch, "_confirm", confirm)
    monkeypatch.setattr(launch, "_snapshot", updated)
    monkeypatch.setattr(launch, "_head", lambda _: ("b" if confirmed else "a") * 40)
    monkeypatch.setattr(launch.time, "sleep", lambda _: None)
    assert main(claimed) == 0
    items = Path(servers[0].thread["path"]).read_text(encoding="utf-8").splitlines()
    text = json.loads(items[-1])["payload"]["content"][0]["text"]
    assert json.loads(text)["revision"] == "b" * 40
    assert main(claimed) == 2
    assert len(servers) == 1


@pytest.mark.parametrize("fault", ["expired", "late", "packet", "history"])
def test_confirmation_binding(fault, claimed, servers, monkeypatch):
    prepare = launch._prepare
    clock = [0]
    confirmed = False

    def confirm(*_):
        nonlocal confirmed
        confirmed = True
        if fault == "expired":
            clock[0] = launch.CONFIRM_SECONDS
        return True

    def updated(*args):
        key, packet, events, text = prepare(*args)
        if confirmed:
            if fault == "late":
                clock[0] = launch.CONFIRM_SECONDS
            elif fault == "packet":
                packet["internal_note"] = "changed"
            elif fault == "history":
                events[0]["event_id"] = "rewritten"
        return key, packet, events, text

    monkeypatch.setattr(launch, "_confirm", confirm)
    monkeypatch.setattr(launch, "_prepare", updated)
    monkeypatch.setattr(launch.time, "monotonic", lambda: clock[0])
    assert main(claimed) == 2
    assert confirmed and not servers
