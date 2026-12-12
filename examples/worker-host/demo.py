"""Start, interrupt, recover, and stop a real local Worker Host pilot process."""

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from madk_core.worker_host.adapters import Offer
from madk_core.worker_host.service import WorkerHost
from madk_core.worker_host.store import HostControl, StateStore


def demo(root: Path) -> None:
    command = [
        sys.executable,
        "-m",
        "madk_core.worker_host",
        "--state-dir",
        str(root),
        "--project",
        "demo",
        "--worker",
        "worker-a",
    ]

    def call(*args: str) -> str:
        return subprocess.run(
            [*command, *args], capture_output=True, check=True, text=True, timeout=10
        ).stdout.strip()

    def report(label, status):
        print(label, json.dumps(status, ensure_ascii=False), flush=True)

    def wait_for(predicate, running=None):
        deadline = time.monotonic() + 10
        status = None
        while time.monotonic() < deadline:
            if running is not None and running.poll() is not None:
                raise RuntimeError(f"Worker Host exited: {running.returncode}")
            status = json.loads(call("status"))
            if predicate(status):
                return status
            time.sleep(0.05)
        raise RuntimeError(f"Unexpected Worker Host status: {status}")

    args = [
        *command,
        "run",
        "--interval",
        "0.1",
        "--stale-after",
        "1",
        "--capability",
        "simulation",
    ]
    process = subprocess.Popen(args)
    try:
        idle = wait_for(
            lambda status: (
                status["online_status"] == "online" and status["execution_state"] == "idle"
            ),
            process,
        )
        report("idle", idle)
        first = ("offer", "demo-1", "--branch", "feature/demo-1", "--steps", "40")
        assert call(*first) == "offered"
        assert call(*first) == "duplicate"
        original = wait_for(lambda status: status["current"] is not None, process)["current"]
        report("started_once", original)

        call("pause")
        call("offer", "demo-2", "--branch", "feature/demo-2", "--steps", "2")
        paused = wait_for(
            lambda status: (
                not status["accepting"] and status["current"]["steps_done"] > original["steps_done"]
            ),
            process,
        )
        report("paused_intake_current_progresses", paused)
        process.kill()
        process.wait(timeout=10)
        stale = wait_for(lambda status: status["online_status"] == "unknown")
        assert stale["current"]["run_id"] == original["run_id"]
        report("crashed_heartbeat_unknown", stale)

        process = subprocess.Popen(args)
        recovered = wait_for(
            lambda status: (
                status["online_status"] == "online"
                and status["current"]["steps_done"] > stale["current"]["steps_done"]
            ),
            process,
        )
        assert recovered["current"]["run_id"] == original["run_id"]
        assert recovered["current"]["started_at"] == original["started_at"]
        assert not recovered["accepting"]
        assert len(list((root / "workspaces").iterdir())) == 1
        report("reconciled_same_run", recovered)
        still_paused = wait_for(lambda status: status["current"] is None, process)
        assert [task["task_id"] for task in still_paused["history"]] == ["demo-1"]
        call("resume")
        finished = wait_for(lambda status: len(status["history"]) == 2, process)
        assert all(task["state"] == "completed" for task in finished["history"])
        assert len({task["workspace"] for task in finished["history"]}) == 2
        report("resumed_distinct_workspaces", finished)
        call("stop")
        assert process.wait(timeout=10) == 0
        stopped = json.loads(call("status"))
        assert stopped["online_status"] == "stopped"
        report("gracefully_stopped", stopped)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)


def heartbeat_samples(root: Path) -> dict:
    """Generate deterministic Host snapshots for an offline monitoring consumer."""
    now = 1_700_000_000.0
    store = StateStore(root)
    control = HostControl(store, "demo", "worker-a")
    host = WorkerHost(control, clock=lambda: now, capabilities=("simulation",))
    store.offer(Offer("demo", "demo-1", "worker-a", "feature/demo-1", "worker-a", "feature/demo-1"))
    store.offer(
        Offer(
            "demo",
            "demo-2",
            "worker-a",
            "feature/demo-2",
            "worker-a",
            "feature/demo-2",
            grant="reserved",
        )
    )

    def sample() -> dict:
        status = control.status(now)
        for task in [status["current"], status["reserved"], *status["history"]]:
            if task is not None:
                task["workspace"] = None
        return status

    snapshots = {}
    with host.session():
        host.poll()
        snapshots["online"] = sample()
        control.request("pause")
        now += 1
        snapshots["paused"] = sample()
        now += 9
        snapshots["age_10_seconds"] = sample()
        now += 1
        snapshots["age_11_seconds"] = sample()
        host.poll()
        control.request("stop")
    snapshots["stopped"] = sample()
    now += 1
    with host.session():
        host.poll()
        snapshots["reconnected"] = sample()
    return snapshots


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--heartbeat-samples",
        action="store_true",
        help="emit deterministic, path-redacted JSON snapshots instead of running the subprocess demo",
    )
    args = parser.parse_args()
    with TemporaryDirectory(prefix="madk-worker-host-demo-") as directory:
        root = Path(directory).resolve()
        if args.heartbeat_samples:
            print(json.dumps(heartbeat_samples(root), indent=2))
        else:
            demo(root)
