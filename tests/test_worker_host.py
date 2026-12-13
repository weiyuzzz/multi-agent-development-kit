import json
import os
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from madk_core.worker_host.adapters import MockExecutor, Offer, RecoverableError
from madk_core.worker_host.service import WorkerHost
from madk_core.worker_host.store import HostControl, StateStore

REPO = Path(__file__).resolve().parents[1]


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


@pytest.fixture
def pilot(tmp_path):
    clock = Clock()
    store = StateStore(tmp_path)
    control = HostControl(store, "project", "worker")
    host = WorkerHost(control, clock=clock, capabilities=("test-capability",))
    return clock, store, control, host


def offer(task_id="task", **changes):
    return replace(
        Offer("project", task_id, "worker", "feature/task", "worker", "feature/task"), **changes
    )


def test_only_verified_assignments_can_start_in_independent_paths(pilot):
    clock, store, control, host = pilot
    for rejected in (
        offer("wrong-project", project="other"),
        offer("wrong-worker", worker="other", owner="other"),
        offer("wrong-owner", owner="other"),
        offer("wrong-branch", observed_branch="feature/other"),
        offer("no-auth", authorized=False),
    ):
        store.offer(rejected)
    with host.session():
        host.poll()
        assert control.status(clock())["current"] is None
        assert not (store.root / "workspaces").exists()
        first = offer("../first", steps=1)
        assert store.offer(first) == "offered"
        assert store.offer(first) == "duplicate"
        store.offer(offer("second", steps=1))
        host.poll()
        original = control.status(clock())["current"]
        assert original["task_id"] == "../first"
        host.poll()
        second = control.status(clock())["current"]
        assert second["task_id"] == "second"
        host.poll()
        assert store.offer(first) == "duplicate"
        host.poll()
        status = control.status(clock())
        assert status["current"] is None
        assert [task["task_id"] for task in status["history"]] == ["../first", "second"]
    paths = [Path(task["workspace"]) for task in (original, second)]
    assert len(set(paths)) == 2
    assert all(path.is_dir() and path.parent == store.root / "workspaces" for path in paths)


def test_pause_keeps_current_work_and_reserved_requires_active_grant(pilot):
    clock, store, control, host = pilot
    store.offer(offer("active", steps=2))
    next_offer = offer("next", grant="reserved")
    store.offer(next_offer)
    store.offer(offer("overflow", grant="reserved"))
    with host.session():
        host.poll()
        status = control.status(clock())
        assert status["reserved"]["task_id"] == "next"
        assert status["reserved"]["workspace"] is None
        control.request("pause")
        host.poll()
        assert control.status(clock())["current"]["steps_done"] == 1
        host.poll()
        assert control.status(clock())["current"] is None
        assert control.status(clock())["reserved"]["task_id"] == "next"
        control.request("resume")
        host.poll()
        assert control.status(clock())["current"] is None
        with pytest.raises(ValueError, match="no valid simulated offer"):
            store.activate("project", "other-worker", "next")
        store.activate("project", "worker", "next")
        assert store.offer(next_offer) == "duplicate"
        host.poll()
        status = control.status(clock())
        assert status["current"]["task_id"] == "next"
        assert status["reserved"]["task_id"] == "overflow"


def test_reserved_revocation_is_observed_during_pause(pilot):
    clock, store, control, host = pilot
    store.offer(offer("reserved", grant="reserved"))
    with host.session():
        host.poll()
        assert control.status(clock())["current"] is None
        assert control.status(clock())["reserved"]["task_id"] == "reserved"
        control.request("pause")
        store.revoke("project", "worker", "reserved")
        host.poll()
        status = control.status(clock())
        assert status["reserved"] is None
        assert status["history"][0]["state"] == "revoked"
        assert status["history"][0]["started_at"] is None


def test_stale_heartbeat_and_offline_keep_execution_and_report_at_three(pilot, caplog):
    clock, store, control, host = pilot
    store.offer(offer())
    with host.session():
        host.poll()
        original = control.status(clock())["current"]
        clock.now = 110
        boundary = control.status(clock())
        assert boundary["online_status"] == "online"
        assert boundary["heartbeat_at"] == 100
        assert boundary["observed_at"] == 110
        assert boundary["stale_after_seconds"] == 10
        clock.now = 111
        stale = control.status(clock())
        assert stale["online_status"] == "unknown"
        assert stale["execution_state"] == "unknown"
        assert stale["heartbeat_at"] == 100
        assert stale["observed_at"] == 111
        assert stale["current"] == original
        store.set_online(False)
        for _ in range(4):
            host.poll()
        status = control.status(clock())
        assert status["online_status"] == "online"
        assert status["current"] == original
        assert status["execution_state"] == "retrying"
        assert status["consecutive_errors"] == 4
        assert status["last_error"] == "source_unavailable"
        assert caplog.text.count("poll failed three times") == 1
        store.set_online(True)
        host.poll()
        status = control.status(clock())
        assert status["current"]["steps_done"] == 1
        assert status["current"]["run_id"] == original["run_id"]
        assert status["consecutive_errors"] == 0
        assert status["last_error"] is None


def test_conflict_holds_slot_until_explicit_revocation(pilot):
    clock, store, control, host = pilot
    store.offer(offer())
    with host.session():
        host.poll()
        original = control.status(clock())["current"]
        assert store.offer(offer(branch="feature/conflict")) == "conflict"
        assert store.offer(offer()) == "conflict"
        store.offer(offer("waiting"))
        host.poll()
        status = control.status(clock())
        assert status["current"] == original
        assert status["execution_state"] == "blocked"
        assert status["block_reason"] == "assignment_conflict"
        store.revoke("project", "worker", "task")
        host.poll()
        status = control.status(clock())
        assert status["history"][0]["state"] == "revoked"
        assert status["current"]["task_id"] == "waiting"
        assert store.offer(offer()) == "revoked"


def test_execution_error_rolls_back_and_retries_without_consuming_a_step(pilot):
    clock, store, control, _ = pilot

    class FailingExecutor(MockExecutor):
        def advance(self, run_id):
            super().advance(run_id)
            raise RecoverableError("executor_unavailable")

    host = WorkerHost(control, clock=clock, executor=FailingExecutor)
    store.offer(offer())
    with host.session():
        host.poll()
        host.poll()
        status = control.status(clock())
        assert status["current"]["steps_done"] == 0
        assert status["last_error"] == "executor_unavailable"


@pytest.mark.parametrize(
    ("fault", "reason"),
    [("receipt", "execution_receipt_missing"), ("workspace", "workspace_missing")],
)
def test_restart_with_missing_evidence_never_restarts_or_releases(pilot, fault, reason):
    clock, store, control, host = pilot
    store.offer(offer())
    with host.session():
        host.poll()
        original = control.status(clock())["current"]
    if fault == "receipt":
        with store.write() as db:
            db.execute("DELETE FROM mock_receipts WHERE run_id = ?", (original["run_id"],))
    else:
        Path(original["workspace"]).rmdir()
    store.offer(offer("waiting"))
    with host.session():
        host.poll()
        status = control.status(clock())
        assert status["execution_state"] == "blocked"
        assert status["block_reason"] == reason
        assert status["current"] == original


def test_custom_heartbeat_deadline_during_pause_stop_and_restart(pilot):
    clock, store, control, _ = pilot
    host = WorkerHost(control, clock=clock, stale_after=4.5)
    store.offer(offer())
    with host.session():
        host.poll()
        original = control.status(clock())["current"]
        control.request("pause")
        clock.now = 104.5
        boundary = control.status(clock())
        assert not boundary["accepting"]
        assert boundary["online_status"] == "online"
        assert boundary["stale_after_seconds"] == 4.5
        assert boundary["observed_at"] == 104.5
        clock.now = 104.75
        stale = control.status(clock())
        assert stale["online_status"] == "unknown"
        assert stale["current"] == original
        host.poll()
        control.request("stop")
        assert not host.poll()

    stopped = control.status(clock())
    assert stopped["stale_after_seconds"] == 4.5
    assert stopped["heartbeat_at"] == stopped["observed_at"] == 104.75
    assert stopped["online_status"] == "stopped"
    assert stopped["current"]["run_id"] == original["run_id"]

    clock.now = 106
    with host.session():
        host.poll()
        recovered = control.status(clock())
        assert recovered["online_status"] == "online"
        assert not recovered["accepting"]
        assert recovered["heartbeat_at"] == recovered["observed_at"] == 106
        assert recovered["current"]["run_id"] == original["run_id"]
        assert recovered["current"]["steps_done"] == stopped["current"]["steps_done"] + 1


def test_heartbeat_sample_demo_matches_schema_and_redacts_workspace():
    env = {**os.environ, "PYTHONPATH": str(REPO / "src")}
    result = subprocess.run(
        [sys.executable, str(REPO / "examples" / "worker-host" / "demo.py"), "--heartbeat-samples"],
        capture_output=True,
        text=True,
        env=env,
        timeout=10,
        check=True,
    )
    samples = json.loads(result.stdout)
    schema = json.loads((REPO / "schemas" / "worker-host-status.schema.json").read_text())
    validator = Draft202012Validator(schema)
    for sample in samples.values():
        validator.validate(sample)
        assert sample["current"]["workspace"] is None
        assert sample["reserved"]["workspace"] is None
        assert sample["history"] == []
    assert samples["age_10_seconds"]["observed_at"] - samples["online"]["heartbeat_at"] == 10
    assert samples["age_10_seconds"]["online_status"] == "online"
    assert samples["age_11_seconds"]["observed_at"] - samples["online"]["heartbeat_at"] == 11
    assert samples["age_11_seconds"]["online_status"] == "unknown"
    assert samples["stopped"]["online_status"] == "stopped"
    assert samples["stopped"]["observed_at"] == samples["stopped"]["heartbeat_at"]
    assert samples["reconnected"]["online_status"] == "online"
    assert samples["reconnected"]["current"]["run_id"] == samples["online"]["current"]["run_id"]


def test_stop_checkpoints_unfinished_work_and_status_matches_schema(pilot):
    clock, store, control, host = pilot
    schema = json.loads((REPO / "schemas" / "worker-host-status.schema.json").read_text())
    validator = Draft202012Validator(schema)
    validator.check_schema(schema)
    initial = control.status(clock())
    validator.validate(initial)
    assert initial["schema_version"] == 2
    assert initial["heartbeat_at"] is None
    assert initial["observed_at"] == clock()
    assert initial["stale_after_seconds"] == 10
    for field in ("observed_at", "stale_after_seconds"):
        partial = {key: value for key, value in initial.items() if key != field}
        assert not validator.is_valid(partial)
    assert not validator.is_valid({**initial, "stale_after_seconds": 0})
    legacy = {
        key: value
        for key, value in initial.items()
        if key
        not in (
            "observed_at",
            "stale_after_seconds",
        )
    }
    validator.validate({**legacy, "schema_version": 1})
    store.offer(offer())
    with host.session():
        host.poll()
        before = control.status(clock())
        validator.validate(before)
        control.request("stop")
        assert host.poll() is False
    status = control.status(clock())
    assert status["online_status"] == "stopped"
    assert status["execution_state"] == "checkpointed"
    assert status["current"] == before["current"]
    assert status["capabilities"] == ["test-capability"]
    validator.validate(status)


@pytest.mark.parametrize("single_task", [False, True])
def test_cli_two_processes_and_hard_crash_reconcile_same_mock_run(tmp_path, single_task):
    command = [
        sys.executable,
        "-m",
        "madk_core.worker_host",
        "--state-dir",
        str(tmp_path),
        "--project",
        "project",
        "--worker",
        "worker",
    ]
    env = {**os.environ, "PYTHONPATH": str(REPO / "src")}

    def call(*args):
        return subprocess.run(
            [*command, *args], env=env, capture_output=True, text=True, timeout=10, check=True
        ).stdout

    def status_when(predicate, processes=()):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            for process in processes:
                assert process.poll() is None, (
                    process.stderr.read() if process.poll() is not None else ""
                )
            status = json.loads(call("status"))
            if predicate(status):
                return status
            time.sleep(0.02)
        pytest.fail(f"unexpected final status: {status}")

    call("offer", "task", "--branch", "feature/task", "--steps", "99999")
    args = [*command, "run", "--interval", "0.04", "--stale-after", "1"]
    if single_task:
        args.extend(["--single-task", "task", "feature/task"])
    processes = []
    try:
        for _ in range(2):
            processes.append(subprocess.Popen(args, env=env, stderr=subprocess.PIPE, text=True))
        deadline = time.monotonic() + 10
        while all(process.poll() is None for process in processes) and time.monotonic() < deadline:
            time.sleep(0.02)
        (loser,) = (process for process in processes if process.poll() is not None)
        (winner,) = (process for process in processes if process.poll() is None)
        assert loser.returncode == 1
        assert "already running" in loser.stderr.read()

        before = status_when(lambda status: status["current"] is not None, (winner,))["current"]
        call("pause")
        winner.kill()
        winner.wait(timeout=10)
        stale = status_when(lambda status: status["online_status"] == "unknown")
        assert stale["current"]["run_id"] == before["run_id"]
        assert stale["accepting"] is False

        restarted = subprocess.Popen(args, env=env, stderr=subprocess.PIPE, text=True)
        processes.append(restarted)
        after = status_when(
            lambda status: (
                status["online_status"] == "online"
                and status["current"]["steps_done"] > stale["current"]["steps_done"]
            ),
            (restarted,),
        )
        assert after["current"]["run_id"] == before["run_id"]
        assert after["current"]["started_at"] == before["started_at"]
        assert after["accepting"] is False
        call("stop")
        assert restarted.wait(timeout=10) == 0
        assert json.loads(call("status"))["execution_state"] == "checkpointed"
        assert len(list((tmp_path / "workspaces").iterdir())) == 1
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=10)
            process.stderr.close()


def test_clock_rollback_does_not_report_online(pilot):
    clock, _, control, host = pilot
    with host.session():
        status = control.status(clock.now - 1)
        assert status["online_status"] == status["execution_state"] == "unknown"
        assert control.status(clock.now)["online_status"] == "online"


def test_boolean_deadline_is_not_a_one_second_timeout(pilot):
    _, _, control, _ = pilot
    with pytest.raises(ValueError):
        WorkerHost(control, stale_after=True)
