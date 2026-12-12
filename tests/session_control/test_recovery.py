import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import jsonschema
import pytest

from madk_core.session_control import Command, Simulator, Target
from madk_core.session_control.recovery import LocalSession

ROOT = Path(__file__).resolve().parents[2]
TARGET = Target("demo", "worker", "assignment", "session")
PAUSE = Command(TARGET, "pause-1", "direct", "pause")
RESUME = Command(TARGET, "resume-1", "leader", "resume")


@pytest.fixture
def path(tmp_path):
    return tmp_path / "session.db"


def child(*args):
    return subprocess.run(
        [sys.executable, *args],
        check=False,
        capture_output=True,
        text=True,
        timeout=20,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
    )


def test_demo_processes(path):
    rows = []
    schema = json.loads((ROOT / "schemas/session-control/receipt.schema.json").read_text())
    for step in ("start", "retry", "verify", "resume"):
        result = child("-m", "madk_core.session_control.recovery_demo", path, step)
        assert result.returncode == 0, result.stderr
        row = json.loads(result.stdout)
        jsonschema.validate(row, schema)
        rows.append(row)
    assert [r["session_state"] for r in rows] == ["unknown", "unknown", "paused", "running"]
    assert [r["leader"] for r in rows] == ["failed", "synced", "synced", "known"]
    assert [r["attempts"] for r in rows] == [1, 2, 2, 0]
    assert len({r["issued_at"] for r in rows[:3]}) == 1
    with closing(sqlite3.connect(path)) as db:
        target_schema = json.loads(
            (ROOT / "schemas/session-control/target.schema.json").read_text()
        )
        binding = json.loads(db.execute("SELECT target FROM session").fetchone()[0])
        jsonschema.validate(binding, target_schema)
        assert db.execute("SELECT id FROM evidence ORDER BY id").fetchall() == [
            ("pause-1",),
            ("resume-1",),
        ]


@pytest.mark.parametrize("durable", [False, True])
def test_process_dies_after_execution_before_receipt(path, durable, monkeypatch):
    session = LocalSession.create(path, TARGET)
    session.issue(PAUSE, leader_online=False)
    result = child(
        "-c",
        """
import os, sys
from pathlib import Path
from madk_core.session_control import Command, Simulator, Target
from madk_core.session_control.recovery import LocalSession
target = Target("demo", "worker", "assignment", "session")
session = LocalSession(Path(sys.argv[1]), target)
execute = Simulator.execute
def crash(self, cmd, result):
    execute(self, cmd, result)
    os._exit(71)
if sys.argv[2] == "True":
    session.reconcile = lambda cmd: os._exit(72)
else:
    Simulator.execute = crash
session.deliver(Command(target, "pause-1", "direct", "pause"))
""",
        path,
        str(durable),
    )
    assert result.returncode == (72 if durable else 71), result.stderr
    monkeypatch.setattr(Simulator, "execute", lambda *_: pytest.fail("replayed"))
    reopened = LocalSession(path, TARGET)
    assert reopened.issue(PAUSE).worker == "unknown"
    assert reopened.deliver(PAUSE).worker == "unknown"
    assert reopened.retry_sync(PAUSE).leader == "synced"
    assert reopened.snapshot(PAUSE)["lease"] == "held"
    with pytest.raises(ValueError):
        reopened.issue(RESUME)
    recovered = LocalSession(path, TARGET)
    assert recovered.reconcile(PAUSE).worker == ("confirmed" if durable else "unknown")
    assert recovered.snapshot(PAUSE)["session_state"] == ("paused" if durable else "unknown")


def test_duplicate_and_sync_without_execution(path, monkeypatch):
    first = LocalSession.create(path, TARGET)
    second = LocalSession(path, TARGET)
    cmd = replace(PAUSE, action="append", message="extra tests")
    first.issue(cmd, leader_online=False)
    receipt = second.deliver(cmd)
    assert receipt.worker == "confirmed" and receipt.leader == "failed"
    monkeypatch.setattr(Simulator, "execute", lambda *_: pytest.fail("replayed"))
    assert first.deliver(cmd) == receipt
    reopened = LocalSession(path, TARGET)
    assert reopened.issue(cmd) == receipt
    assert reopened.retry_sync(cmd).attempts == 2
    assert first.retry_sync(cmd).attempts == 2
    for changed in (replace(cmd, message="other"), PAUSE, replace(cmd, channel="leader")):
        with pytest.raises(ValueError, match="conflict"):
            reopened.issue(changed)


@pytest.mark.parametrize("field", ["project_id", "agent_id", "assignment_id", "session_id"])
def test_binding(path, field):
    session = LocalSession.create(path, TARGET)
    session.issue(PAUSE)
    other = replace(TARGET, **{field: "wrong"})
    with pytest.raises(ValueError, match="target"):
        LocalSession(path, other)
    with pytest.raises(ValueError):
        session.deliver(replace(PAUSE, target=other))


@pytest.mark.parametrize("decision", ["approve", "deny"])
def test_approval(path, decision):
    cmd = replace(PAUSE, action="expand_scope")
    LocalSession.create(path, TARGET).issue(cmd)
    assert LocalSession(path, TARGET).deliver(cmd).worker == "awaiting_approval"
    LocalSession(path, TARGET).decide(cmd, decision)
    receipt = LocalSession(path, TARGET).deliver(cmd)
    assert receipt.decision == decision
    assert receipt.worker == ("confirmed" if decision == "approve" else "rejected")


def test_timeout_without_evidence(path):
    session = LocalSession.create(path, TARGET)
    session.issue(PAUSE)
    session.timeout(PAUSE)
    reopened = LocalSession(path, TARGET)
    assert reopened.reconcile(PAUSE).worker == "unknown"
    assert reopened.deliver(PAUSE).worker == "unknown"
    with pytest.raises(ValueError):
        reopened.issue(RESUME)


def test_no_implicit_reset(path):
    with pytest.raises(sqlite3.OperationalError):
        LocalSession(path, TARGET)
    LocalSession.create(path, TARGET)
    with pytest.raises(FileExistsError):
        LocalSession.create(path, TARGET)
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA user_version = 2")
    with pytest.raises(ValueError, match="format"):
        LocalSession(path, TARGET)
