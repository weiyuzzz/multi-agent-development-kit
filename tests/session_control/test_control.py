import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import jsonschema
import pytest

from madk_core.session_control import Command, Control, Target
from madk_core.session_control.__main__ import main

TARGET = Target("p", "w", "a", "s")
PAUSE = Command(TARGET, "1", "direct", "pause")
RESUME = Command(TARGET, "2", "leader", "resume")


@pytest.fixture
def control():
    return Control(TARGET)


def test_lost_pause_and_late_notifications(control):
    control.sim.leader_online = False
    first = control.issue(PAUSE)
    assert (first.worker, first.leader, control.state) == ("sent", "failed", "pause_requested")
    assert control.deliver(PAUSE, lose_receipt=True).worker == "pending"
    assert control.state == "pause_requested"
    assert control.timeout(PAUSE).worker == "unknown"
    assert control.retry_sync(PAUSE).attempts == 2
    control.sim.leader_online = True
    synced = control.retry_sync(PAUSE)
    assert (synced.worker, synced.leader, synced.attempts) == ("unknown", "synced", 3)
    assert control.sim.inbox == {"1": PAUSE}
    assert control.retry_sync(PAUSE) == synced
    assert control.issue(PAUSE) == control.deliver(PAUSE) == synced
    assert control.snapshot(PAUSE)["lease"] == "held"
    assert control.state == "unknown"
    with pytest.raises(ValueError):
        control.verify_not_executed(PAUSE)
    with pytest.raises(ValueError):
        control.issue(RESUME)
    assert control.reconcile(PAUSE).worker == "confirmed"
    assert control.state == "paused"
    assert control.issue(RESUME).leader == "known"
    assert control.state == "paused"
    control.deliver(RESUME)
    control.timeout(PAUSE)
    control.reconcile(PAUSE)
    control.deliver(PAUSE)
    assert control.state == "running"
    assert control.sim.executions == [PAUSE, RESUME]


def test_no_evidence_blocks_until_explicit_check(control):
    control.issue(PAUSE)
    control.timeout(PAUSE)
    assert control.reconcile(PAUSE).worker == "unknown"
    assert control.deliver(PAUSE).worker == "unknown"
    assert control.state == "unknown"
    assert control.verify_not_executed(PAUSE).worker == "cancelled"
    assert control.deliver(PAUSE).worker == "cancelled"
    assert not control.sim.executions


@pytest.mark.parametrize("field", ["project_id", "agent_id", "assignment_id", "session_id"])
def test_wrong_binding(control, field):
    control.issue(PAUSE)
    other = replace(PAUSE, target=replace(TARGET, **{field: "other"}))
    for operation in (
        control.issue,
        control.deliver,
        control.timeout,
        control.retry_sync,
        control.reconcile,
    ):
        with pytest.raises(ValueError, match="target"):
            operation(other)
    assert not control.sim.executions


@pytest.mark.parametrize(
    "change", [{"channel": "leader"}, {"message": "extra"}, {"action": "resume"}]
)
def test_conflict(control, change):
    control.issue(PAUSE)
    with pytest.raises(ValueError, match="conflict"):
        control.issue(replace(PAUSE, **change))
    assert control.sim.inbox == {"1": PAUSE}


@pytest.mark.parametrize("action", ["expand_scope", "change_permissions", "high_risk"])
@pytest.mark.parametrize("decision", ["approve", "deny"])
def test_review(control, action, decision):
    cmd = replace(PAUSE, action=action)
    assert control.issue(cmd).leader == "synced"
    assert control.deliver(cmd).worker == "awaiting_approval"
    assert not control.sim.executions
    record = control.decide(cmd, decision)
    assert control.decide(cmd, decision) == record
    with pytest.raises(ValueError):
        control.decide(cmd, "approve" if decision == "deny" else "deny")
    result = control.deliver(cmd)
    assert result.worker == ("confirmed" if decision == "approve" else "rejected")
    assert control.sim.executions == ([cmd] if decision == "approve" else [])


@pytest.mark.parametrize("result", ["failed", "rejected"])
def test_negative_outcomes(control, result):
    control.issue(PAUSE)
    assert control.deliver(PAUSE, result=result).worker == result
    assert control.state == "running"
    second = replace(PAUSE, command_id="3")
    control.issue(second)
    control.deliver(second)
    control.issue(RESUME)
    control.deliver(RESUME, result=result, lose_receipt=True)
    control.timeout(RESUME)
    control.reconcile(RESUME)
    assert control.state == "paused"


def test_out_of_order(control):
    with pytest.raises(ValueError):
        control.deliver(PAUSE)
    assert control.issue(RESUME).worker == "rejected"
    assert control.issue(replace(PAUSE, command_id="x", action="shell")).worker == "unsupported"
    control.issue(PAUSE)
    with pytest.raises(ValueError):
        control.issue(replace(RESUME, command_id="3"))
    assert not control.sim.executions


def test_parallel_duplicates_and_sync_only(control):
    cmd = replace(PAUSE, action="append", message="more tests")
    control.sim.leader_online = False

    def submit(_):
        control.issue(cmd)
        return control.deliver(cmd)

    with ThreadPoolExecutor(8) as pool:
        receipts = list(pool.map(submit, range(64)))
        assert len(set(receipts)) == 1
        assert receipts[0].worker == "confirmed"
        assert receipts[0].leader == "failed"
        control.sim.leader_online = True
        retries = list(pool.map(control.retry_sync, [cmd] * 64))
    assert all(r.attempts == 2 and r.leader == "synced" for r in retries)
    assert control.sim.executions == [cmd]


def test_demo(capsys):
    main()
    rows = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [row["session_state"] for row in rows] == [
        "pause_requested",
        "unknown",
        "unknown",
        "paused",
        "running",
    ]
    assert all(datetime.fromisoformat(row["issued_at"]).utcoffset() == timedelta() for row in rows)
    assert len({row["issued_at"] for row in rows[:4]}) == 1
    root = Path(__file__).resolve().parents[2]
    schema = json.loads(
        (root / "schemas/session-control/receipt.schema.json").read_text(encoding="utf-8")
    )
    for row in rows:
        jsonschema.validate(row, schema)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**rows[1], "lease": "released"}, schema)
