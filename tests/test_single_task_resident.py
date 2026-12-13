"""Supervised local simulation only. No GitHub or model calls."""

import json
import os
import subprocess
import sys
import time
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from madk_core.worker_host.adapters import Offer
from madk_core.worker_host.service import WorkerHost
from madk_core.worker_host.store import HostControl, StateStore

TASK = Offer("pilot", "selected", "mac", "feature/one", "mac", "feature/one", steps=3)
OTHER = replace(TASK, task_id="other", branch="feature/two", observed_branch="feature/two")


def resident(control, task=TASK):
    return WorkerHost(control, single_task=(task.task_id, task.branch))


@pytest.fixture
def control(tmp_path):
    return HostControl(StateStore(tmp_path), TASK.project, TASK.worker)


@pytest.mark.parametrize(
    "changes",
    [
        {"worker": "other", "owner": "other"},
        {"owner": "other"},
        {"branch": "other", "observed_branch": "other"},
        {"observed_branch": "other"},
        {"authorized": False},
        {"revoked": True},
        {"conflict": True},
    ],
)
def test_invalid_offer_never_falls_back_to_another_task(control, changes):
    control.store.offer(OTHER)
    control.store.offer(replace(TASK, **changes))
    host = resident(control)
    with host.session():
        host.poll()
        assert control.status()["block_reason"] == "assignment_conflict"
        assert not (control.store.root / "workspaces").exists()


def test_reserved_pause_outage_and_revocation(control):
    store = control.store
    store.offer(replace(TASK, grant="reserved"))
    store.offer(OTHER)
    host = resident(control)
    with host.session():
        host.poll()
        assert control.status()["block_reason"] == "awaiting_active"
        assert control.status()["current"] is None
        control.request("pause")
        store.activate(*control.key, TASK.task_id)
        host.poll()
        assert control.status()["current"] is None
        control.request("resume")
        host.poll()
        before = control.status()["current"]
        assert before["task_id"] == TASK.task_id
        store.set_online(False)
        host.poll()
        assert control.status()["current"] == before
        assert control.status()["execution_state"] == "retrying"
        store.set_online(True)
        store.revoke(*control.key, TASK.task_id)
        host.poll()
        host.poll()
        assert control.status()["current"] is None
        assert [row["state"] for row in control.status()["history"]] == ["revoked"]


def test_held_checkpoint_cannot_be_advanced_by_another_selection(control):
    control.store.offer(TASK)
    control.store.offer(OTHER)
    first = resident(control)
    with first.session():
        first.poll()
    before = control.status()["current"]
    for choice in (OTHER, replace(TASK, branch="wrong")):
        second = resident(control, choice)
        with second.session():
            second.poll()
            assert control.status()["block_reason"] == "other_task_held"
            assert control.status()["current"] == before
    with first.session():
        first.poll()
        assert control.status()["current"]["run_id"] == before["run_id"]
        assert control.status()["current"]["steps_done"] == 1


def test_single_task_process_pilot(control):
    """Run the actual CLI with a competing host and late, duplicated offers."""
    store = control.store
    command = [
        sys.executable,
        "-m",
        "madk_core.worker_host",
        "--state-dir",
        str(store.root),
        "--project",
        TASK.project,
        "--worker",
        TASK.worker,
        "run",
        "--interval",
        "0.05",
        "--stale-after",
        "2",
        "--capability",
        "simulation",
        "--single-task",
    ]
    env = {"PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
    for name in ("PATH", "SYSTEMROOT", "TEMP", "TMP", "HOME", "USERPROFILE"):
        if name in os.environ:
            env[name] = os.environ[name]

    def wait_for(predicate):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            assert process.poll() is None
            status = control.status()
            if predicate(status):
                return status
            time.sleep(0.02)
        pytest.fail("Worker did not reach expected checkpoint")

    store.offer(OTHER)
    selected = [*command, TASK.task_id, TASK.branch]
    process = subprocess.Popen(selected, env=env)
    try:
        idle = wait_for(lambda s: s["execution_state"] == "idle" and s["online_status"] == "online")
        live = wait_for(lambda s: s["heartbeat_at"] > idle["heartbeat_at"])
        assert live["current"] is None
        loser = subprocess.run(
            [*command, OTHER.task_id, OTHER.branch],
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        assert loser.returncode == 1 and "already running" in loser.stderr
        assert store.offer(TASK) == "offered"
        assert store.offer(TASK) == "duplicate"
        done = wait_for(lambda s: len(s["history"]) == 1)
        assert done["history"][0]["task_id"] == TASK.task_id
        assert done["history"][0]["steps_done"] == TASK.steps
        assert done["history"][0]["state"] == "completed"
        assert store.offer(TASK) == "duplicate"
        after = wait_for(lambda s: s["heartbeat_at"] > done["heartbeat_at"])
        assert after["history"] == done["history"] and after["current"] is None
        control.request("stop")
        assert process.wait(timeout=10) == 0
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)
    assert control.status()["online_status"] == "stopped"
    with closing(store.connect()) as db:
        assert db.execute("SELECT COUNT(*) FROM mock_receipts").fetchone()[0] == 1
    assert len(list((store.root / "workspaces").iterdir())) == 1
    print(
        json.dumps(
            {
                "heartbeat_samples": [s["heartbeat_at"] for s in (idle, live, done, after)],
                "competitor_exit": loser.returncode,
                "completed": len(after["history"]),
                "steps": after["history"][0]["steps_done"],
                "stop": control.status()["online_status"],
            }
        )
    )


def test_only_selected_preexisting_reservation_is_reconciled(control):
    store = control.store
    store.offer(replace(TASK, grant="reserved"))
    initial = WorkerHost(control)
    with initial.session():
        initial.poll()
    control.request("pause")
    store.revoke(*control.key, TASK.task_id)
    other = resident(control, OTHER)
    with other.session():
        other.poll()
        assert control.status()["reserved"]["task_id"] == TASK.task_id
    selected = resident(control)
    with selected.session():
        selected.poll()
        assert control.status()["reserved"] is None
        assert control.status()["history"][0]["state"] == "revoked"
        assert not (store.root / "workspaces").exists()
