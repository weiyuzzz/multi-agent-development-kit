"""Real process boundaries, including termination after the UsageIndex commit."""

import json
import os
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from runpy import run_path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from madk_core.sync_host.store import connect, enqueue, health
from madk_core.usage_index import UsageIndex

ROOT = Path(__file__).resolve().parents[2]
ENV = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
DEMO = run_path(str(ROOT / "docs/sync-host/demo.py"))
SEED = DEMO["seed"]


def validator(name):
    schema = json.loads((ROOT / f"schemas/sync-host/{name}.schema.json").read_text())
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FormatChecker())


LOG = validator("log")
STATUS = validator("health")
PUBLIC = validator("public-metadata")
RECOVERY = validator("registry-recovery")


def cli(root, command, code=0):
    result = subprocess.run(
        [sys.executable, "-m", "madk_core.sync_host", "--state-dir", str(root), command],
        env=ENV,
        check=False,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == code, result
    assert not result.stderr
    lines = [json.loads(line) for line in result.stdout.splitlines()]
    for item in lines:
        if "code" in item:
            LOG.validate(item)
        elif command.startswith("github-"):
            PUBLIC.validate(item)
        elif command == "registry-recover":
            RECOVERY.validate(item)
        else:
            STATUS.validate(item)
    return lines[-1]


@contextmanager
def running(root, crash_window=False):
    args = ["-m", "madk_core.sync_host", "--state-dir", str(root), "run"]
    if crash_window:
        args = [
            "-c",
            """
import sys
from pathlib import Path
from madk_core.sync_host import serve
root = Path(sys.argv[1])
def pause():
    (root / 'committed').touch()
    # Block until killed, or exit without acknowledging if the parent disappears.
    sys.stdin.read()
    raise SystemExit(1)
sys.exit(serve(root, after_import=pause))
""",
            str(root),
        ]
    proc = subprocess.Popen(
        [sys.executable, *args], env=ENV, stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    try:
        yield proc
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=10)
        proc.stdin.close()
        proc.stdout.close()
        proc.stderr.close()


def wait_for(root, predicate):
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        state = health(root)
        if predicate(state):
            return state
        time.sleep(0.05)
    pytest.fail(f"Last health: {state}")


def report(root):
    path = root / f"usage-{health(root)['generation']}.sqlite3"
    assert path.exists()
    return UsageIndex(path).report(generated_at="2026-01-01T00:00:00Z")


def stop(root, proc):
    cli(root, "stop")
    out, err = proc.communicate(timeout=10)
    assert proc.returncode == 0 and not err
    assert str(root) not in out and "worker-a" not in out
    logs = [json.loads(line) for line in out.splitlines()]
    for item in logs:
        LOG.validate(item)
    assert [item["code"] for item in logs] == ["started", "acknowledged", "stopped"]
    assert cli(root, "status")["phase"] == "stopped"


def test_offline_single_owner_rebuild(tmp_path):
    cli(tmp_path, "offline")
    with running(tmp_path) as proc:
        wait_for(tmp_path, lambda h: h["phase"] == "running")
        SEED(tmp_path)
        SEED(tmp_path)
        for command in ("run", "rebuild"):
            assert cli(tmp_path, command, 2)["code"] == "already_running"
        before = cli(tmp_path, "status")
        assert before["offline"] and before["pending"] == 1
        assert before["last_observed_at"] == "2026-01-01T00:00:00.000000Z"
        assert before["last_successful_sync_at"] is None
        cli(tmp_path, "online")
        synced = wait_for(tmp_path, lambda h: h["pending"] == 0)
        assert synced["last_successful_sync_at"] > before["last_observed_at"]
        stop(tmp_path, proc)
    original = report(tmp_path)
    assert original["projects"][0]["cursor"] == 3
    assert len(original["usage"]["active_usage"]) == 1
    (tmp_path / "usage-0.sqlite3").unlink()
    assert cli(tmp_path, "run", 1)["code"] == "check_source_or_rebuild"
    assert cli(tmp_path, "status")["phase"] == "failed"
    cli(tmp_path, "rebuild")
    assert report(tmp_path) == original


def test_kill_after_import_before_ack(tmp_path):
    SEED(tmp_path)
    with running(tmp_path, crash_window=True) as proc:
        wait_for(tmp_path, lambda h: (tmp_path / "committed").exists())
        proc.kill()
        proc.wait(timeout=10)
    status = cli(tmp_path, "status")
    assert status["phase"] == "interrupted"
    assert status["pending"] == 1 and status["last_successful_sync_at"] is None
    assert report(tmp_path)["projects"][0]["cursor"] == 3
    with running(tmp_path) as proc:
        wait_for(tmp_path, lambda h: h["pending"] == 0)
        stop(tmp_path, proc)
    recovered = report(tmp_path)
    assert recovered["projects"][0]["cursor"] == 3
    assert len(recovered["usage"]["active_usage"]) == 1
    cli(tmp_path, "rebuild")
    assert report(tmp_path) == recovered


def test_conflict_is_not_acknowledged_or_logged(tmp_path):
    SEED(tmp_path)
    with connect(tmp_path) as db:
        batch = json.loads(db.execute("SELECT batch FROM source").fetchone()[0])
    batch["events"][0][1]["actor_id"] = "private-marker"
    enqueue(tmp_path, "alpha", batch["events"], head=3, observed_at="2026-01-02T00:00:00Z")
    assert cli(tmp_path, "run", 1)["code"] == "source_conflict"
    state = cli(tmp_path, "status")
    assert state["phase"] == "failed" and state["pending"] == 1
    assert report(tmp_path)["projects"][0]["cursor"] == 3
    assert cli(tmp_path, "private-marker", 2)["code"] == "invalid_arguments"


def test_rebuild_failure_keeps_current_generation(tmp_path, monkeypatch):
    from madk_core.sync_host import serve

    SEED(tmp_path)
    with running(tmp_path) as proc:
        wait_for(tmp_path, lambda h: h["pending"] == 0)
        stop(tmp_path, proc)
    old = report(tmp_path)

    def fail(*args, **kwargs):
        raise OSError("private-marker")

    monkeypatch.setattr(UsageIndex, "ingest", fail)
    assert serve(tmp_path, rebuild=True) == 1
    assert health(tmp_path)["generation"] == 0
    assert health(tmp_path)["phase"] == "failed"
    assert report(tmp_path) == old


def test_offline_survives_restart_and_rebuild(tmp_path):
    cli(tmp_path, "offline")
    SEED(tmp_path)
    with running(tmp_path) as proc:
        wait_for(tmp_path, lambda h: h["phase"] == "running")
        cli(tmp_path, "stop")
        assert proc.wait(timeout=10) == 0
    cli(tmp_path, "rebuild")
    assert report(tmp_path)["projects"] == []
    with running(tmp_path) as proc:
        wait_for(tmp_path, lambda h: h["phase"] == "running")
        status = cli(tmp_path, "status")
        assert status["pending"] == 1 and status["offline"]
        cli(tmp_path, "online")
        wait_for(tmp_path, lambda h: h["pending"] == 0)
        stop(tmp_path, proc)
    assert report(tmp_path)["projects"][0]["cursor"] == 3


def test_schema_and_source_loss(tmp_path):
    SEED(tmp_path)
    with connect(tmp_path) as db:
        batch = json.loads(db.execute("SELECT batch FROM source").fetchone()[0])
    schema = validator("batch").schema
    schema["properties"]["events"]["items"]["prefixItems"][1] = json.loads(
        (ROOT / "schemas/event.schema.json").read_text()
    )
    Draft202012Validator(schema, format_checker=FormatChecker()).validate(batch)
    with pytest.raises(ValueError):
        enqueue(tmp_path, "alpha", [], head=0, observed_at="2026-01-01")
    cli(tmp_path, "rebuild")
    (tmp_path / "source.db").unlink()
    assert cli(tmp_path, "rebuild", 1)["code"] == "check_state_directory"


def test_registry_replay_after_process_restart(tmp_path):
    from madk_core.registry_sync import PendingSyncError, RegistrySync

    demo = run_path(str(ROOT / "docs/sync-host/registry_demo.py"))
    stage, view = demo["stage"], demo["view"]
    initial, final = demo["INITIAL"], demo["FINAL"]
    stage(tmp_path, "alpha", 4, initial, range(1, 5))
    stage(tmp_path, "beta", 7, initial)
    assert cli(tmp_path, "registry-recover")["applied"] == 2
    alpha = view(tmp_path, "alpha")
    beta = view(tmp_path, "beta")
    assert [m["agent_id"] for m in alpha["members"]] == ["alpha-worker"]
    assert {m["account_id"] for m in beta["members"]} == {"shared-account", "beta-private"}
    assert "beta" not in json.dumps(alpha)
    assert {q["unit"]: q["value"] for q in alpha["quotas"]} == {"percent": 64, "tokens": 120}
    assert {q["account_id"]: q["value"] for q in beta["quotas"] if q["unit"] == "percent"} == {
        "shared-account": 64,
        "beta-private": 25,
    }
    for project, data in (("alpha", alpha), ("beta", beta)):
        assert [lease["lease_id"] for lease in data["usage"]["active_usage"]] == [
            project + "-lease"
        ]

    RegistrySync(tmp_path / "registry").enqueue_unavailable("alpha")
    cli(tmp_path, "registry-recover")
    offline = view(tmp_path, "alpha")
    assert offline["sync"]["status"] == "offline"
    assert offline["usage"] == alpha["usage"]
    cli(tmp_path, "offline")
    assert cli(tmp_path, "github-check", 1)["status"] == "offline"
    assert cli(tmp_path, "github-status")["last_successful_sync_at"] is None
    stage(tmp_path, "alpha", 7, final, {6, 7})
    assert cli(tmp_path, "registry-recover")["offline"]
    with running(tmp_path) as proc:
        wait_for(tmp_path, lambda h: h["phase"] == "running")
        assert cli(tmp_path, "registry-recover", 2)["code"] == "already_running"
        with pytest.raises(PendingSyncError):
            view(tmp_path, "alpha")
        proc.kill()
        proc.wait(timeout=10)
    cli(tmp_path, "online")
    with running(tmp_path) as proc:

        def recovered(state):
            try:
                return view(tmp_path, "alpha")["sync"]["status"] == "gap"
            except PendingSyncError:
                return False

        wait_for(tmp_path, recovered)
        cli(tmp_path, "stop")
        out, err = proc.communicate(timeout=10)
        assert proc.returncode == 0 and not err
        assert "registry_applied" in out and "alpha" not in out
    gap = view(tmp_path, "alpha")
    assert gap["sync"]["cursor"] == 4 and gap["sync"]["head_revision"] == 7
    assert gap["quotas"] == alpha["quotas"]
    stage(tmp_path, "alpha", 7, final, {5})
    assert cli(tmp_path, "registry-recover")["applied"] == 1
    completed = view(tmp_path, "alpha")
    assert completed["sync"]["cursor"] == 7 and completed["sync"]["status"] == "current"
    assert len(completed["usage"]["active_usage"]) == 1
    quotas = {q["unit"]: q for q in completed["quotas"]}
    assert quotas["tokens"]["value"] == 120
    percent = quotas["percent"]
    assert percent["state"] == "unknown" and percent["value"] is None
    assert percent["observed_at"] < percent["received_at"] < completed["sync"]["last_synced_at"]
    stage(tmp_path, "alpha", 7, final)
    assert cli(tmp_path, "registry-recover")["applied"] == 1
    assert view(tmp_path, "alpha") == completed
    assert cli(tmp_path, "registry-recover")["applied"] == 0


def test_reject_wrong_source_and_redact_conflicts(tmp_path):
    from madk_core.event_store import JsonlEventStore
    from madk_core.registry_sync import RegistrySync
    from madk_core.sync_host.registry import queue_export

    demo = run_path(str(ROOT / "docs/sync-host/registry_demo.py"))
    path = demo["FILES"] / "alpha.jsonl"
    with pytest.raises(ValueError):
        queue_export(tmp_path, "beta", path, head=7)
    with pytest.raises(ValueError):
        queue_export(tmp_path, "alpha", path, head=6)
    assert not (tmp_path / "registry").exists()

    demo["stage"](tmp_path, "alpha", 7, demo["FINAL"])
    cli(tmp_path, "registry-recover")
    original = demo["view"](tmp_path, "alpha")
    event = JsonlEventStore(path).read_all()[0]
    event["actor_id"] = "private-marker"
    sync = RegistrySync(tmp_path / "registry")
    sync.enqueue("alpha", [(1, event)], through_revision=7, synced_at=demo["FINAL"])
    outcome = cli(tmp_path, "registry-recover", 1)
    assert outcome["rejected"] == 1 and outcome["applied"] == 0
    assert "private-marker" not in json.dumps(outcome)
    assert demo["view"](tmp_path, "alpha") == original


@pytest.mark.skipif(sys.platform != "win32", reason="Windows background launcher")
def test_background_heartbeat_and_rebuild(tmp_path):
    root = tmp_path / "host with spaces"
    cli(root, "offline")
    SEED(root)
    try:
        initial = cli(root, "start")
        assert initial["phase"] == "running" and initial["pending"] == 1
        # The launcher has already exited and closed its captured streams.
        later = wait_for(root, lambda h: h["heartbeat_at"] > initial["heartbeat_at"])
        assert later["phase"] == "running"
        assert cli(root, "start", 2)["code"] == "already_running"
        cli(root, "online")
        synced = wait_for(root, lambda h: not h["pending"])
    finally:
        cli(root, "stop")
        wait_for(root, lambda h: h["phase"] == "stopped")

    original = report(root)
    assert original["projects"][0]["cursor"] == 3
    (root / f"usage-{synced['generation']}.sqlite3").unlink()
    assert cli(root, "start", 1)["code"] == "check_source_or_rebuild"
    assert health(root)["phase"] == "failed"
    cli(root, "rebuild")
    assert report(root) == original
    assert health(root)["last_successful_sync_at"] == synced["last_successful_sync_at"]
    for path in root.glob("host-*.jsonl"):
        for line in path.read_text().splitlines():
            LOG.validate(json.loads(line))
