import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import jsonschema
import pytest

from madk_core.host_session import Binding, HostSession
from madk_core.session_control import Command, Simulator, Target
from madk_core.worker_host.adapters import Offer, RecoverableError
from madk_core.worker_host.service import WorkerHost
from madk_core.worker_host.store import HostControl, StateStore, identity_key

ROOT = Path(__file__).resolve().parents[2]
TARGET = Target("p", "w", "a", "s")
BOUND = Binding(TARGET, "task", identity_key("p", "task"))
PAUSE = Command(TARGET, "p1", "direct", "pause")
RESUME = Command(TARGET, "r1", "leader", "resume")


@pytest.fixture
def control(tmp_path):
    store = StateStore(tmp_path)
    control = HostControl(store, "p", "w")
    for task, grant in [("task", "active"), ("other", "reserved")]:
        store.offer(Offer("p", task, "w", task, "w", task, grant=grant, steps=3))
    host = WorkerHost(control)
    with host.session():
        host.poll()
    return control


def steps(control):
    return control.status()["current"]["steps_done"]


def test_intake_is_independent(control):
    with HostSession(control, BOUND).open(create=True) as bridge:
        control.request("pause")
        assert bridge.step() and steps(control) == 1
        assert bridge.send(PAUSE).worker == "confirmed"
        control.request("resume")
        assert control.status()["accepting"]
        assert not bridge.step() and steps(control) == 1
        assert bridge.send(RESUME).worker == "confirmed"
        assert bridge.step() and steps(control) == 2
        assert bridge.send(PAUSE).worker == "confirmed"
        assert bridge.snapshot(PAUSE)["session_state"] == "running"
        assert bridge.step()
        assert control.status()["current"] is None
        assert control.status()["reserved"]["task_id"] == "other"
    with pytest.raises(ValueError):
        bridge.step()


def test_unknown_restart_sync_and_duplicate(control, monkeypatch):
    with HostSession(control, BOUND).open(create=True) as bridge:
        original = bridge.send(PAUSE, leader_online=False, lose_receipt=True)
        assert (original.worker, original.leader) == ("unknown", "failed")
        assert not bridge.step()
    monkeypatch.setattr(Simulator, "execute", lambda *_: pytest.fail("replay"))
    with HostSession(control, BOUND).open() as bridge:
        assert bridge.send(PAUSE) == original
        with pytest.raises(ValueError, match="conflict"):
            bridge.send(replace(PAUSE, message="different"))
        assert bridge.retry_sync(PAUSE).leader == "synced"
        assert bridge.retry_sync(PAUSE).attempts == 2
        assert bridge.snapshot(PAUSE)["lease"] == "held"
        with pytest.raises(ValueError):
            bridge.send(RESUME)
        assert not bridge.step()
        assert bridge.verify(PAUSE).worker == "confirmed"
        assert not bridge.step()
    assert steps(control) == 0


@pytest.mark.parametrize("field", ["project_id", "agent_id", "assignment_id", "session_id"])
def test_identity(control, field):
    target = replace(TARGET, **{field: "wrong"})
    with HostSession(control, BOUND).open(create=True) as bridge, pytest.raises(ValueError):
        bridge.send(replace(PAUSE, target=target))
    with pytest.raises(ValueError), HostSession(control, replace(BOUND, target=target)).open():
        pytest.fail("accepted wrong target")
    assert steps(control) == 0


def test_reserved_wrong_run_and_rebinding(control):
    with pytest.raises(ValueError):
        replace(BOUND, run_id="another")
    reserved = Binding(TARGET, "other", identity_key("p", "other"))
    with pytest.raises(ValueError), HostSession(control, reserved).open(create=True):
        pytest.fail("reserved run started")
    with HostSession(control, BOUND).open(create=True):
        pass
    changed = replace(BOUND, target=replace(TARGET, assignment_id="other"))
    with pytest.raises(FileExistsError), HostSession(control, changed).open(create=True):
        pytest.fail("rebound")
    assert steps(control) == 0


def test_revoke_offline_stale(control):
    now = [100]
    with HostSession(control, BOUND, clock=lambda: now[0]).open(create=True) as bridge:
        bridge.send(PAUSE, lose_receipt=True)
        control.store.set_online(False)
        with pytest.raises(RecoverableError):
            bridge.verify(PAUSE)
        control.store.set_online(True)
        now[0] += 11
        assert control.status(now[0])["online_status"] == "unknown"
        with pytest.raises(ValueError):
            bridge.step()
        assert bridge.snapshot(PAUSE)["session_state"] == "unknown"
    with HostSession(control, BOUND).open() as bridge:
        control.store.revoke("p", "w", "task")
        with pytest.raises(ValueError):
            bridge.verify(PAUSE)
        assert bridge.snapshot(PAUSE)["lease"] == "held"
    assert steps(control) == 0


def test_demo(tmp_path):
    directory = tmp_path / "demo"
    rows = []
    for stage in ("start", "retry", "verify", "resume"):
        result = subprocess.run(
            [sys.executable, "-m", "madk_core.host_session", directory, stage],
            check=True,
            capture_output=True,
            text=True,
            timeout=20,
            env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        )
        rows.append(json.loads(result.stdout))
    assert [row["steps_done"] for row in rows] == [1, 1, 1, 2]
    assert [row["session_state"] for row in rows] == ["unknown", "unknown", "paused", "running"]
    assert [row["leader"] for row in rows] == ["failed", "synced", "synced", "known"]
    assert {row["lease"] for row in rows} == {"held"}
    assert len({row["run_id"] for row in rows}) == 1
    manifest = directory / "host-session" / rows[0]["run_id"] / "binding.json"
    schema = ROOT / "schemas/host-session/binding.schema.json"
    jsonschema.validate(json.loads(manifest.read_text()), json.loads(schema.read_text()))
