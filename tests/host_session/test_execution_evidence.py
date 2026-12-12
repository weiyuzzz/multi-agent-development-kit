import json
from pathlib import Path

import jsonschema
import pytest

from madk_core.host_session.execution_evidence import verify

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def trace():
    return json.loads(
        (ROOT / "docs/host-session/execution-example.json").read_text(encoding="utf-8")
    )


def check(trace, expected="unknown"):
    result = verify(trace, expected_task_id="demo-53", timeout_ms=1000)
    assert result.status == expected
    assert result.lease == "held" and result.retry is False
    return result


def test_schema_and_repeated_verification(trace):
    schema = json.loads((ROOT / "schemas/host-session/execution-evidence.schema.json").read_text())
    jsonschema.validate(trace, schema)
    before = json.dumps(trace)
    assert check(trace, "passed") == check(trace, "passed")
    assert json.dumps(trace) == before
    trace["events"][-1].pop("attempts")
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(trace, schema)


@pytest.mark.parametrize("position", range(4))
def test_wrong_task_even_on_one_event(trace, position):
    trace["events"][position]["task_id"] = "other"
    assert check(trace).reason == "identity_mismatch"


@pytest.mark.parametrize("end", range(4))
def test_no_prefix_proves_completion(trace, end):
    trace["events"] = trace["events"][:end]
    check(trace)


@pytest.mark.parametrize(
    "order",
    [
        [0, 0, 2, 3],
        [1, 0, 2, 3],
        [0, 3, 2],
        [0, 2, 2, 3],
        [0, 2, 3, 3],
        [0, 2, 3, 1],
        [0, 2, 3, 0],
    ],
)
def test_wrong_phase_even_with_valid_sequence_and_clock(trace, order):
    trace["events"] = [
        dict(trace["events"][i], seq=n, elapsed_ms=n) for n, i in enumerate(order, 1)
    ]
    check(trace)


@pytest.mark.parametrize(
    "field,value",
    [
        ("elapsed_ms", 1000),
        ("elapsed_ms", 1001),
        ("elapsed_ms", 899),
        ("elapsed_ms", None),
        ("seq", 5),
        ("seq", 3),
        ("seq", 4.0),
        ("complete", False),
        ("complete", 1),
        ("attempts", True),
        ("files_changed", -1),
        ("tool_calls", "0"),
        ("executions", None),
        ("unexpected", 0),
    ],
)
def test_invalid_audit(trace, field, value):
    trace["events"][-1][field] = value
    check(trace)


@pytest.mark.parametrize(
    "field", ["attempts", "files_changed", "tool_calls", "submissions", "executions", "complete"]
)
def test_missing_audit_field(trace, field):
    del trace["events"][-1][field]
    check(trace)


@pytest.mark.parametrize(
    "field", ["attempts", "files_changed", "tool_calls", "submissions", "executions"]
)
def test_extra_activity(trace, field):
    trace["events"][-1][field] += 1
    assert check(trace, "failed").reason == field


@pytest.mark.parametrize(
    "status,reply,expected",
    [
        ("ready", "MADK-R3-OK", "unknown"),
        ("succeeded", None, "unknown"),
        ("failed", "MADK-R3-OK", "failed"),
        ("cancelled", "", "failed"),
        ("succeeded", "MADK-R3-OK\n", "failed"),
        ("succeeded", "private-test-text", "failed"),
    ],
)
def test_terminal(trace, status, reply, expected):
    trace["events"][2].update(status=status, reply=reply)
    assert "private-test-text" not in repr(check(trace, expected))


def test_incomplete_or_invalid_plan(trace):
    for task, timeout in [("other", 1000), ("", 1000), ("demo-53", True), ("demo-53", 0)]:
        assert verify(trace, expected_task_id=task, timeout_ms=timeout).status == "unknown"
    trace["schema_version"] = True
    check(trace)


def test_fast_task_without_intermediate_poll(trace):
    del trace["events"][1]
    for i, event in enumerate(trace["events"], 1):
        event["seq"] = i
    check(trace, "passed")
