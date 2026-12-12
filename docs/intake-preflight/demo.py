"""Exercise intake preflight and crash reconciliation using local synthetic Git inputs."""

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from madk_core import intake_preflight
from madk_core.intake_preflight.__main__ import main
from madk_core.intake_preflight.git_checkout import git
from madk_core.worker_host.adapters import LocalSource, Offer
from madk_core.worker_host.service import WorkerHost
from madk_core.worker_host.store import HostControl, StateStore, identity_key

PROJECT = "demo-project"
WORKER = "demo-worker"
BRANCH = "feature/demo"


class ObservingSource(LocalSource):
    def assigned_to(self, project, worker):
        return []


def create_repo(source):
    source.mkdir()
    git(source, "init", "--template=", "-b", BRANCH)
    (source / "fixture.txt").write_text("Synthetic assignment contents\n")
    git(source, "add", "--", "fixture.txt")
    git(
        source,
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.test",
        "commit",
        "-m",
        "Synthetic Git baseline",
    )
    return git(source, "rev-parse", "HEAD")


def packet(task_id):
    return {
        "schema_version": "1.0",
        "assignment_id": task_id,
        "project_id": PROJECT,
        "issue_ref": "demo/project#1",
        "assignment_type": "active",
        "goal": "Fixture",
        "scope": [],
        "out_of_scope": [],
        "acceptance_criteria": ["Local workspace verified"],
        "dependencies": [],
        "points": 1,
        "branch": BRANCH,
        "tests": [],
        "delivery": [],
        "reserved_continuation_authorized": False,
        "preferred_worker_agent_id": WORKER,
        "created_by_leader": "demo-leader",
    }


def run(root):
    source = root / "source"
    commit = create_repo(source)
    state = root / "preflight"
    store = StateStore(root / "host")
    control = HostControl(store, PROJECT, WORKER)

    def command(action, task):
        filename = root / f"{task}.json"
        filename.write_text(json.dumps(packet(task)), encoding="utf-8")
        return [
            action,
            "--state-dir",
            str(state),
            "--host-state-dir",
            str(store.root),
            "--project",
            PROJECT,
            "--worker",
            WORKER,
            "--packet",
            str(filename),
            "--repository",
            "demo/project",
            "--source",
            str(source),
            "--expected-commit",
            commit,
        ]

    def invoke(action, task, *, blocked=False):
        result = subprocess.run(
            [sys.executable, "-m", "madk_core.intake_preflight", *command(action, task)],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        if result.returncode != int(blocked):
            raise RuntimeError(result.stderr or result.stdout)
        return json.loads(result.stdout)

    host = WorkerHost(control, source=ObservingSource, stale_after=120)
    with host.session():
        host.poll()
        store.offer(Offer(PROJECT, "first", WORKER, BRANCH, WORKER, BRANCH))
        prepared = invoke("prepare", "first")
        assert (
            prepared["outcome"] == "prepared"
            and invoke("prepare", "first")["outcome"] == "duplicate"
        )
        print("prepared one pinned workspace; duplicate did not create another")

        store.set_online(False)
        assert invoke("prepare", "first", blocked=True)["reason"] == "source_unavailable"
        store.set_online(True)
        print("source unavailable; no new intake")

        store.offer(Offer(PROJECT, "interrupted", WORKER, BRANCH, WORKER, BRANCH))
        status = subprocess.run(
            [
                sys.executable,
                str(Path(__file__).resolve()),
                "--interrupt-after-clone",
                *command("prepare", "interrupted"),
            ],
            timeout=20,
            check=False,
        )
        assert status.returncode == 73
        print("simulated hard exit after cloning and before the final receipt")

    restart = WorkerHost(control, source=ObservingSource, stale_after=120)
    with restart.session():
        restart.poll()
        assert invoke("reconcile", "first")["workspace"] == prepared["workspace"]
        pending = invoke("prepare", "interrupted", blocked=True)
        assert pending["reason"] == "reconciliation_required"
        recovered = invoke("reconcile", "interrupted")
        assert recovered["outcome"] == "reconciled" and recovered["run_id"] == pending["run_id"]
        print("restart verified both existing checkouts without cloning")

        checkout = Path(prepared["workspace"])
        sentinel = checkout / "keep.txt"
        sentinel.write_text("Existing local work\n")
        assert invoke("reconcile", "first", blocked=True)["reason"] == "workspace_dirty"
        assert sentinel.read_text() == "Existing local work\n"

        store.offer(Offer(PROJECT, "foreign", WORKER, BRANCH, WORKER, BRANCH))
        foreign = state / "workspaces" / identity_key(PROJECT, "foreign")
        foreign.mkdir()
        untouched = foreign / "keep.txt"
        untouched.write_text("Existing directory\n")
        assert invoke("prepare", "foreign", blocked=True)["reason"] == "workspace_exists"
        assert untouched.read_text() == "Existing directory\n"
        assert list(foreign.iterdir()) == [untouched]
        assert control.status()["current"] is None
        print("dirty and unowned directories stayed unchanged; Host never dispatched the fixture")


def interrupt(args):
    clone = intake_preflight.clone

    def clone_then_exit(*parameters):
        clone(*parameters)
        os._exit(73)

    intake_preflight.clone = clone_then_exit
    raise SystemExit(main(args))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--interrupt-after-clone":
        interrupt(sys.argv[2:])
    else:
        with TemporaryDirectory(prefix="madk-intake-demo-") as directory:
            run(Path(directory).resolve())
