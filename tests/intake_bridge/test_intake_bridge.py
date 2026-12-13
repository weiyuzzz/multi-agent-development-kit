"""Synthetic Git inputs only. The executor is the Host's SQLite counter."""

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from runpy import run_path

import pytest
from jsonschema import Draft202012Validator

from madk_core.intake_bridge import IntakeBridge
from madk_core.intake_preflight import LocalBinding
from madk_core.intake_preflight.git_checkout import git
from madk_core.worker_host.adapters import LocalSource, MockExecutor, Offer
from madk_core.worker_host.store import HostAlreadyRunning, HostControl, StateStore

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = run_path(str(ROOT / "docs/intake-preflight/demo.py"))
PROJECT, WORKER, BRANCH = (FIXTURE[key] for key in ("PROJECT", "WORKER", "BRANCH"))
OFFER = Offer(PROJECT, "first", WORKER, BRANCH, WORKER, BRANCH)
SCHEMA = json.loads((ROOT / "schemas/intake-bridge/result.schema.json").read_text())
VALIDATE = Draft202012Validator(SCHEMA)


def check(result, expected, reason=None):
    VALIDATE.validate(result.to_dict())
    assert result.outcome == expected, result
    if reason:
        assert result.reason == reason


def bridge(root, binding, *, packet=None, worker=WORKER, project=PROJECT, clock=lambda: 100):
    control = HostControl(StateStore(root / "host"), project, worker)
    return IntakeBridge(
        root / "intake", control, packet or FIXTURE["packet"]("first"), binding, clock=clock
    )


@pytest.fixture
def prepared(tmp_path):
    source = tmp_path / "source"
    binding = LocalBinding("demo/project", source, FIXTURE["create_repo"](source))
    b = bridge(tmp_path, binding)
    b.control.store.offer(replace(OFFER, task_id="unrelated"))
    b.control.store.offer(OFFER)
    with b.session():
        result = b.prepare()
        check(result, "prepared")
        assert result.workspace == b.checkout
        assert str(tmp_path) not in repr(result)
        assert "workspace" not in result.to_dict()
    return b


def untouched(b):
    assert b.control.status(100)["current"] is None
    with closing(b.control.store.connect()) as db:
        assert MockExecutor(db).inspect(b.run_id) is None


def test_exact_dispatch_only_once(tmp_path, prepared, monkeypatch):
    b = prepared
    calls = []
    start = MockExecutor.start

    def trace(self, run_id, workspace, steps):
        calls.append((run_id, workspace, git(workspace, "rev-parse", "HEAD")))
        return start(self, run_id, workspace, steps)

    monkeypatch.setattr(MockExecutor, "start", trace)
    check(b.claim(), "blocked", "session_required")
    with b.session():
        check(b.prepare(), "duplicate")
        with pytest.raises(HostAlreadyRunning), bridge(tmp_path, b.binding).session():
            pytest.fail("Competing Host acquired the lock")
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: b.claim(), range(2)))
        assert all(r.workspace == b.checkout for r in results)
        assert sorted(r.outcome for r in results) == ["duplicate", "started"]
        assert b.control.store.offer(OFFER) == "duplicate"
        check(b.claim(), "duplicate")
        status = b.control.status(100)
        assert (status["project"], status["worker"]) == (PROJECT, WORKER)
        current = status["current"]
        assert (current["task_id"], current["branch"], current["run_id"]) == (
            "first",
            BRANCH,
            b.run_id,
        )
        assert not b.slot.exists()
        assert calls == [(b.run_id, b.checkout, b.binding.expected_commit)]
    with bridge(tmp_path, b.binding).session() as restarted:
        check(restarted.claim(), "duplicate")
        assert restarted.control.status(100)["current"] == current
        assert len(calls) == 1


def test_rebind_attempts_fail(tmp_path, prepared):
    b = prepared
    packet = FIXTURE["packet"]("first")
    for changed in (
        bridge(tmp_path, b.binding, project="another"),
        bridge(tmp_path, b.binding, worker="another"),
        bridge(tmp_path, b.binding, packet=packet | {"assignment_id": "other"}),
        bridge(tmp_path, b.binding, packet=packet | {"branch": "feature/wrong"}),
        bridge(tmp_path, b.binding, packet=packet | {"assignment_type": "reserved"}),
        bridge(tmp_path, replace(b.binding, expected_commit="0" * 40)),
        bridge(tmp_path, replace(b.binding, repository="other/repo")),
        IntakeBridge(tmp_path / "different", b.control, packet, b.binding, clock=lambda: 100),
    ):
        with changed.session():
            check(changed.claim(), "blocked")
        untouched(changed)
    assert not b.intent.exists()


def test_gate_changes_after_prepare(prepared, monkeypatch):
    b = prepared
    with b.session():
        b.control.request("pause")
        check(b.claim(), "blocked")
        b.control.request("resume")
        b.control.store.set_online(False)
        check(b.claim(), "blocked", "source_unavailable")
        b.control.store.set_online(True)
        with monkeypatch.context() as m:
            m.setattr(LocalSource, "observe", lambda *_: replace(OFFER, grant="reserved"))
            check(b.claim(), "blocked", "reserved_offer")
        with monkeypatch.context() as m:
            m.setattr(LocalSource, "observe", lambda *_: replace(OFFER, authorized=False))
            check(b.claim(), "blocked", "authorization_mismatch")
        b.control.store.revoke(PROJECT, WORKER, "first")
        check(b.claim(), "blocked", "authorization_mismatch")
        untouched(b)
        assert not b.intent.exists()


def test_stale_and_stop(tmp_path, prepared):
    tick = [100]
    with bridge(tmp_path, prepared.binding, clock=lambda: tick[0]).session() as b:
        tick[0] += 11
        check(b.claim(), "blocked", "host_unavailable")
        untouched(b)
    with b.session():
        b.control.request("stop")
        check(b.claim(), "blocked", "stop_requested")
        untouched(b)


def test_dirty_and_drift_preserve_files(prepared):
    b = prepared
    with b.session():
        b.slot.mkdir(parents=True)
        sentinel = b.slot / "keep"
        sentinel.write_text("mine")
        check(b.claim(), "blocked", "slot_occupied")
        assert sentinel.read_text() == "mine"
        b.slot.rename(b.slot.with_name("saved"))
        dirty = b.checkout / "keep"
        dirty.write_text("mine")
        check(b.claim(), "blocked", "workspace_dirty")
        assert dirty.read_text() == "mine"
        git(
            b.binding.source,
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture@example.test",
            "commit",
            "--allow-empty",
            "-m",
            "Moved branch",
        )
        check(b.claim(), "blocked", "branch_drift")
        assert dirty.read_text() == "mine"
        untouched(b)


@pytest.mark.parametrize("when", ["before_commit", "after_commit"])
def test_process_death_never_starts_twice(tmp_path, prepared, when):
    b = prepared
    program = """
import os,sys
from pathlib import Path
from madk_core.intake_bridge import IntakeBridge
from madk_core.intake_preflight import LocalBinding
from madk_core.worker_host.adapters import MockExecutor
from madk_core.worker_host.store import StateStore,HostControl
import json
root=Path(sys.argv[1])
packet=json.loads(sys.argv[2])
control=HostControl(StateStore(root/'host'),packet['project_id'],packet['preferred_worker_agent_id'])
binding=LocalBinding('demo/project',root/'source',sys.argv[3])
start=MockExecutor.start
def counted(*args):
    result=start(*args)
    (root/'called').touch(exist_ok=False)
    if sys.argv[4]=='before_commit':
        os._exit(73)
    return result
MockExecutor.start=counted
with IntakeBridge(root/'intake',control,packet,binding,clock=lambda:100).session() as b:
    if b.claim().outcome=='started':
        os._exit(74)
"""
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            program,
            str(tmp_path),
            json.dumps(b.packet),
            b.binding.expected_commit,
            when,
        ],
        check=False,
        timeout=60,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
    )
    assert proc.returncode == (73 if when == "before_commit" else 74)
    assert (tmp_path / "called").exists()
    with bridge(tmp_path, b.binding).session() as restarted:
        if when == "before_commit":
            check(restarted.claim(), "blocked", "reconciliation_required")
            untouched(restarted)
        else:
            check(restarted.claim(), "duplicate")
            assert restarted.control.status(100)["current"]["steps_done"] == 0
        assert b.intent.is_file()
        assert git(b.checkout, "rev-parse", "HEAD") == b.binding.expected_commit


def test_replaced_checkout_and_missing_evidence_block(prepared):
    b = prepared
    with b.session():
        original = b.checkout.with_name("original")
        b.checkout.rename(original)
        b.checkout.mkdir()
        (b.checkout / "mine").write_text("keep")
        check(b.claim(), "blocked", "binding_mismatch")
        assert (b.checkout / "mine").read_text() == "keep"
        b.checkout.rename(original.with_name("replacement"))
        original.rename(b.checkout)
        b.ready.write_text("incomplete")
        check(b.claim(), "blocked", "binding_mismatch")
        untouched(b)


def test_long_path_and_real_duplicate(tmp_path):
    source = tmp_path / "source"
    FIXTURE["create_repo"](source)
    name = "fixture-" + "x" * 70 + ".txt"
    (source / name).write_text("synthetic")
    git(source, "add", "--", name)
    git(
        source,
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.test",
        "commit",
        "-m",
        "Long fixture",
    )
    binding = LocalBinding("demo/project", source, git(source, "rev-parse", "HEAD"))
    control = HostControl(StateStore(tmp_path / "host"), PROJECT, WORKER)
    control.store.offer(OFFER)
    state = tmp_path / ("long " + "x" * max(8, 139 - len(str(tmp_path / "long "))))
    with IntakeBridge(
        state, control, FIXTURE["packet"]("first"), binding, clock=lambda: 100
    ).session() as b:
        assert len(str(b.checkout / name)) > 260
        result = b.prepare()
        check(result, "prepared")
        started = b.claim()
        check(started, "started")
        assert result.workspace == started.workspace == b.checkout
        check(b.claim(), "duplicate")
        assert git(b.checkout, "rev-parse", "HEAD") == binding.expected_commit
        assert "core.longpaths=" not in git(b.checkout, "config", "--local", "--list")


def test_fractional_deadline_matches_host(tmp_path, prepared):
    tick = [1700000000.1]
    b = IntakeBridge(
        tmp_path / "intake",
        prepared.control,
        prepared.packet,
        prepared.binding,
        clock=lambda: tick[0],
        stale_after=0.1,
    )
    with b.session():
        tick[0] = 1700000000.2
        assert b.control.status(tick[0])["online_status"] == "online"
        assert b.verify_binding() == b.digest()
        tick[0] += 0.000001
        check(b.claim(), "blocked", "host_unavailable")
        untouched(b)
