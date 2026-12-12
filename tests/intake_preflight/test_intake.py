import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from jsonschema import Draft202012Validator

from madk_core import intake_preflight
from madk_core.intake_preflight import IntakePreflight, LocalBinding, git_checkout
from madk_core.intake_preflight.git_checkout import git
from madk_core.worker_host.adapters import LocalSource, Offer
from madk_core.worker_host.service import WorkerHost
from madk_core.worker_host.store import HostControl, StateStore, identity_key

ROOT = Path(__file__).resolve().parents[2]
BRANCH = "feature/task"
PROJECT = "sample"
WORKER = "worker-a"
COMMIT_OPTIONS = ("-c", "user.name=Fixture", "-c", "user.email=fixture@example.test")


class ObservationOnly(LocalSource):
    def assigned_to(self, project, worker):
        return []


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


@pytest.fixture(autouse=True)
def report_synthetic_git_failure(monkeypatch):
    """Show only diagnostic labels, never paths, arguments or environment values."""
    commands = {
        "check-ref-format",
        "clone",
        "commit",
        "config",
        "init",
        "ls-files",
        "read-tree",
        "rev-parse",
        "show-ref",
        "status",
        "symbolic-ref",
        "switch",
    }

    def capture(argv, *, check, **kwargs):
        result = subprocess.run(argv, check=check, **kwargs)
        if result.returncode:
            action = next((arg for arg in argv[1:] if arg in commands), "other")
            error = result.stderr.lower()
            patterns = {
                b"filename too long": "long-path",
                b"file name too long": "long-path",
                b"cannot create": "create-failed",
                b"unable to create": "create-failed",
                b"no such file or directory": "path-not-found",
                b"directory name is invalid": "invalid-directory",
                b"does not appear to be a git repository": "source-repository-not-found",
                b"could not read from remote repository": "local-transport-read-failed",
                b"could not open": "open-failed",
                b"cannot spawn": "spawn-failed",
                b"not allowed": "not-allowed",
                b"invalid path": "invalid-path",
                b"permission denied": "permission-denied",
                b"unable to checkout": "checkout-failed",
                b"cannot handle": "transport-failed",
            }
            categories = sorted({label for pattern, label in patterns.items() if pattern in error})
            safe_words = {
                b"fatal",
                b"error",
                b"warning",
                b"invalid",
                b"argument",
                b"cannot",
                b"could",
                b"unable",
                b"failed",
                b"create",
                b"open",
                b"write",
                b"read",
                b"mkdir",
                b"checkout",
                b"work",
                b"tree",
                b"file",
                b"directory",
                b"path",
                b"long",
                b"not",
                b"found",
                b"permission",
                b"denied",
                b"index",
                b"pack",
                b"input",
                b"output",
                b"temporary",
                b"working",
                b"current",
                b"chdir",
                b"exceeds",
                b"copy",
                b"access",
                b"bad",
                b"filename",
                b"limit",
                b"length",
                b"too",
            }
            # Letter-only vocabulary keeps useful error terms without leaking a complete path.
            keywords = b" ".join(
                token for token in re.findall(rb"[a-z]+", error) if token in safe_words
            ).decode("ascii")
            print(
                f"synthetic Git {action}: exit={result.returncode} "
                f"cwd_chars={len(str(kwargs['cwd']))} categories={','.join(categories) or 'other'} "
                f"keywords={keywords}"
            )
        return result

    monkeypatch.setattr(
        git_checkout,
        "subprocess",
        SimpleNamespace(
            run=capture, DEVNULL=subprocess.DEVNULL, TimeoutExpired=subprocess.TimeoutExpired
        ),
    )


@pytest.fixture
def pilot(tmp_path):
    source = (tmp_path / "synthetic-source").resolve()
    source.mkdir()
    git(source, "init", "--template=", "-b", BRANCH)
    (source / ".gitignore").write_text("ignored.txt\n")
    (source / "tracked.txt").write_text("synthetic text\n")
    git(source, "add", "--", ".gitignore", "tracked.txt")
    git(source, *COMMIT_OPTIONS, "commit", "-m", "Fixture")
    binding = LocalBinding("demo/project", source, git(source, "rev-parse", "HEAD"))

    clock = Clock()
    store = StateStore(tmp_path / "host")
    control = HostControl(store, PROJECT, WORKER)
    preflight = IntakePreflight(tmp_path / "preflight", control, clock=clock)
    worker = WorkerHost(control, clock=clock, source=ObservationOnly)
    packet = json.loads(
        (ROOT / "examples/project/.madk/assignments/assignment-packet.example.json").read_text()
    )
    packet.update(
        project_id=PROJECT,
        preferred_worker_agent_id=WORKER,
        assignment_id="task-1",
        issue_ref="demo/project#1",
        branch=BRANCH,
        assignment_type="active",
    )
    with worker.session():
        worker.poll()
        yield clock, store, control, preflight, binding, packet


def offer(**changes):
    return replace(Offer(PROJECT, "task-1", WORKER, BRANCH, WORKER, BRANCH), **changes)


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"project_id": "different-project"}, "wrong_project"),
        ({"preferred_worker_agent_id": "different-worker"}, "wrong_worker"),
        (
            {"assignment_type": "reserved", "reserved_continuation_authorized": True},
            "active_packet_required",
        ),
        ({"issue_ref": "demo/other#1"}, "wrong_repository"),
        ({"points": False}, "invalid_packet"),
    ],
)
def test_invalid_packets_never_touch_workspace(pilot, changes, reason):
    _, store, _, preflight, binding, packet = pilot
    store.offer(offer())
    decision = preflight.prepare(packet | changes, binding)
    assert (decision.outcome, decision.reason) == ("blocked", reason)
    assert not (preflight.root / "workspaces").exists()


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"owner": "another"}, "authorization_mismatch"),
        ({"worker": "another"}, "authorization_mismatch"),
        ({"authorized": False}, "authorization_mismatch"),
        ({"revoked": True}, "authorization_mismatch"),
        ({"grant": "reserved"}, "reserved_offer"),
        ({"observed_branch": "feature/drift"}, "branch_drift"),
    ],
)
def test_simulated_offer_must_still_authorize_active_intake(pilot, changes, reason):
    _, store, _, preflight, binding, packet = pilot
    supplied = offer(**(changes | {"revoked": False}))
    store.offer(supplied)
    if changes.get("revoked"):
        store.revoke(PROJECT, WORKER, "task-1")
    assert preflight.prepare(packet, binding).reason == reason
    assert not (preflight.root / "workspaces").exists()


def test_workspace_is_independent_and_reopened_deterministically(pilot):
    _, store, control, preflight, binding, packet = pilot
    store.offer(offer())
    schema = json.loads((ROOT / "schemas/intake-preflight/result.schema.json").read_text())
    validator = Draft202012Validator(schema)
    validator.check_schema(schema)
    first = preflight.prepare(packet, binding)
    assert first.outcome == "prepared"
    validator.validate(first.to_dict())
    target = Path(first.workspace)
    assert binding.source not in target.parents and store.root not in target.parents
    assert git(target, "rev-parse", "HEAD") == binding.expected_commit
    assert git(target, "symbolic-ref", "HEAD") == f"refs/heads/{BRANCH}"
    assert (target / "tracked.txt").read_text() == (binding.source / "tracked.txt").read_text()
    assert control.status(100)["current"] is None
    reopened = IntakePreflight(preflight.root, control, clock=lambda: 100)
    duplicate = reopened.prepare(packet, binding)
    assert (duplicate.outcome, duplicate.workspace) == ("duplicate", None)
    validator.validate(duplicate.to_dict())
    assert (
        reopened.prepare(packet | {"goal": "Contradictory packet"}, binding).reason
        == "delivery_conflict"
    )
    reconciled = reopened.reconcile(packet, binding)
    assert (reconciled.outcome, reconciled.run_id, reconciled.workspace) == (
        "reconciled",
        first.run_id,
        first.workspace,
    )
    validator.validate(reconciled.to_dict())

    second = packet | {"assignment_id": "task-2"}
    store.offer(offer(task_id="task-2"))
    separately_prepared = preflight.prepare(second, binding)
    assert separately_prepared.outcome == "prepared"
    assert separately_prepared.workspace != first.workspace


def test_prepare_and_reconcile_with_a_long_git_checkout_path(pilot):
    clock, store, control, preflight, binding, packet = pilot
    filename = "fixture-" + "x" * 70 + ".txt"
    (binding.source / filename).write_text("synthetic long path\n")
    git(binding.source, "add", "--", filename)
    git(binding.source, *COMMIT_OPTIONS, "commit", "-m", "Synthetic long path fixture")
    pinned = replace(binding, expected_commit=git(binding.source, "rev-parse", "HEAD"))

    # Keep Python-owned receipt paths below the legacy Windows limit while Git
    # must create a tracked file above it (as well as its own packed objects).
    parent = preflight.root.parent
    name = "long state " + "x" * max(8, 139 - len(str(parent / "long state ")))
    state = parent / name
    run_id = identity_key(PROJECT, packet["assignment_id"])
    target = state / "workspaces" / run_id / "checkout"
    assert len(str(target / filename)) > 260
    pack = target / ".git" / "objects" / "pack" / ("pack-" + "a" * 40 + ".pack")
    assert len(str(pack)) > 260

    store.offer(offer())
    service = IntakePreflight(state, control, clock=clock)
    prepared = service.prepare(packet, pinned)
    assert (prepared.outcome, prepared.reason) == ("prepared", None)
    assert Path(prepared.workspace) == target
    assert "core.longpaths=" not in git(target, "config", "--local", "--list")
    assert service.reconcile(packet, pinned).outcome == "reconciled"


def test_paused_disconnected_and_stale_host_cannot_reclaim(pilot):
    clock, store, control, preflight, binding, packet = pilot
    store.offer(offer())
    prepared = preflight.prepare(packet, binding)
    assert prepared.outcome == "prepared"
    control.request("pause")
    assert preflight.prepare(packet, binding).reason == "intake_paused"
    control.request("resume")
    store.set_online(False)
    assert preflight.reconcile(packet, binding).reason == "source_unavailable"
    store.set_online(True)
    clock.now = 111
    assert control.status(clock())["online_status"] == "unknown"
    assert preflight.prepare(packet, binding).reason == "host_unavailable"
    assert preflight.reconcile(packet, binding).reason == "host_unavailable"
    assert Path(prepared.workspace).is_dir()


def test_branch_tip_must_match_simulated_authorization(pilot):
    _, store, _, preflight, binding, packet = pilot
    store.offer(offer())
    assert preflight.prepare(packet, replace(binding, expected_commit="HEAD")).reason == (
        "expected_commit_required"
    )
    git(binding.source, *COMMIT_OPTIONS, "commit", "--allow-empty", "-m", "Drift")
    assert preflight.prepare(packet, binding).reason == "branch_drift"
    assert not (preflight.root / "workspaces").exists()
    git(binding.source, "branch", "other")
    assert preflight.prepare(packet | {"branch": "other"}, binding).reason == "branch_drift"


def test_preexisting_directory_and_changed_checkout_are_never_overwritten(pilot):
    _, store, _, preflight, binding, packet = pilot
    store.offer(offer())
    store.offer(offer(task_id="foreign"))
    foreign = preflight.root / "workspaces" / identity_key(PROJECT, "foreign")
    foreign.mkdir(parents=True)
    sentinel = foreign / "keep"
    sentinel.write_text("operator work")
    foreign_packet = packet | {"assignment_id": "foreign"}
    assert preflight.prepare(foreign_packet, binding).reason == "workspace_exists"
    assert preflight.reconcile(foreign_packet, binding).reason == "workspace_unverified"
    assert list(foreign.iterdir()) == [sentinel]
    assert sentinel.read_text() == "operator work"

    first = preflight.prepare(packet, binding)
    assert first.outcome == "prepared"
    checkout = Path(first.workspace)
    ignored = checkout / "ignored.txt"
    ignored.write_text("ignored local work")
    assert preflight.reconcile(packet, binding).reason == "workspace_dirty"
    assert ignored.read_text() == "ignored local work"
    ignored.unlink()
    git(checkout, "switch", "-c", "other")
    assert preflight.reconcile(packet, binding).reason == "workspace_branch_changed"


def test_public_git_config_is_checked_before_inspecting_existing_work(pilot):
    _, store, _, preflight, binding, packet = pilot
    store.offer(offer())
    checkout = Path(preflight.prepare(packet, binding).workspace)
    git(checkout, "config", "--local", "filter.synthetic.clean", "must-not-run")
    assert preflight.reconcile(packet, binding).reason == "workspace_config_changed"


def test_concurrent_delivery_creates_only_one_checkout(pilot):
    _, store, control, preflight, binding, packet = pilot
    store.offer(offer())

    def attempt(_):
        contender = IntakePreflight(preflight.root, control, clock=lambda: 100)
        return contender.prepare(packet, binding)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(attempt, range(2))
    assert [d.outcome for d in (first, second)].count("prepared") == 1
    assert {d.outcome for d in (first, second)} <= {"prepared", "blocked", "duplicate"}
    assert len(list((preflight.root / "workspaces").iterdir())) == 1


def test_rechecks_authorization_after_checkout_and_retains_files(pilot, monkeypatch):
    _, store, _, preflight, binding, packet = pilot
    store.offer(offer())
    clone = intake_preflight.clone

    def clone_then_revoke(*args):
        clone(*args)
        store.revoke(PROJECT, WORKER, "task-1")

    monkeypatch.setattr(intake_preflight, "clone", clone_then_revoke)
    result = preflight.prepare(packet, binding)
    assert (result.outcome, result.reason) == ("blocked", "authorization_mismatch")
    assert (preflight.root / "workspaces" / result.run_id / "checkout" / "tracked.txt").is_file()
    assert preflight.reconcile(packet, binding).reason == "authorization_mismatch"


def test_host_current_assignment_prevents_preparing_another(pilot):
    clock, store, _, preflight, binding, packet = pilot
    worker = "occupied-worker"
    control = HostControl(store, PROJECT, worker)
    actual_host = WorkerHost(control, clock=clock)
    store.offer(offer(task_id="prior", worker=worker, owner=worker))
    service = IntakePreflight(preflight.root, control, clock=clock)
    with actual_host.session():
        actual_host.poll()
        assert control.status(clock())["current"]["task_id"] == "prior"
        store.offer(offer(worker=worker, owner=worker))
        result = service.prepare(packet | {"preferred_worker_agent_id": worker}, binding)
        assert result.reason == "host_occupied"
        assert not (preflight.root / "workspaces").exists()


def test_demo_recovers_after_a_real_exit_without_running_fixture_task():
    result = subprocess.run(
        [sys.executable, str(ROOT / "docs/intake-preflight/demo.py")],
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        capture_output=True,
        text=True,
        check=True,
        timeout=45,
    )
    assert "hard exit" in result.stdout
    assert "verified both existing checkouts without cloning" in result.stdout
    assert "Host never dispatched the fixture" in result.stdout
