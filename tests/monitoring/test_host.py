import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from madk_core.monitoring import query

SCHEMA = Path(__file__).resolve().parents[2] / "schemas/monitoring/response.schema.json"
validator = Draft202012Validator(
    json.loads(SCHEMA.read_text(encoding="utf8")), format_checker=FormatChecker()
)
START = datetime(2026, 1, 1, tzinfo=UTC)
T = START.timestamp()
HOST = {
    "schema_version": 2,
    "project": "demo",
    "worker": "worker-a",
    "heartbeat_at": T,
    "observed_at": T,
    "stale_after_seconds": 10,
    "online_status": "online",
    "execution_state": "running",
    "accepting": False,
    "stop_requested": False,
    "current": {"task_id": "demo-1", "run_id": "a" * 64, "workspace": "/private"},
    "reserved": {"task_id": "demo-2", "run_id": "b" * 64},
    "log": "private",
    "credential": "private",
}


def snapshot(host):
    return {
        "projects": [{"project_id": "demo"}],
        "workers": [
            {"project_id": "demo", "agent_id": "worker-a", "membership": "enabled", "host": host}
        ],
        "assignments": [
            {
                "project_id": "demo",
                "agent_id": "worker-a",
                "assignment_id": "grant",
                "status": "active",
                "issue_ref": "example/app#1",
                "lease_status": "held",
            }
        ],
    }


def read(data, age=0, resource="workers", scope=None):
    now = (START + timedelta(seconds=age)).isoformat().replace("+00:00", "Z")
    result = query(
        data, "demo", resource, as_of=now, authorized_projects={"demo"} if scope is None else scope
    )
    validator.validate(result)
    assert "private" not in json.dumps(result)
    return result


@pytest.mark.parametrize(
    "limit,age,expected",
    [
        (10, 10, "online"),
        (10, 11, "unknown"),
        (10, 299, "unknown"),
        (10, 300, "unknown"),
        (2.5, 2.5, "online"),
        (2.5, 2.500001, "unknown"),
        (301, 300, "online"),
    ],
)
def test_cached_host(limit, age, expected):
    data = snapshot(HOST | {"stale_after_seconds": limit})
    worker = read(data, age)["data"][0]
    assert worker["availability"] == expected
    assert worker["freshness"] == ("fresh" if expected == "online" else "stale")
    assert worker["heartbeat_at"] == worker["host"]["observed_at"] == "2026-01-01T00:00:00Z"
    assert worker["host"]["stale_after_seconds"] == limit
    assert worker["host"]["current"] == {"task_id": "demo-1", "run_id": "a" * 64}
    assert worker["host"]["reserved"]["task_id"] == "demo-2"
    assert worker["assignment_id"] is None
    assert read(data, age, "assignments")["data"][0]["lease_status"] == "held"


@pytest.mark.parametrize(
    "bad",
    [
        {"observed_at": T - 1},
        {"heartbeat_at": None},
        {"observed_at": T + 1},
        {"heartbeat_at": True},
        {"observed_at": float("inf")},
        {"heartbeat_at": 1e100},
        *[
            {"stale_after_seconds": v}
            for v in (None, 0, -1, True, "10", float("nan"), float("inf"))
        ],
    ],
)
def test_untrusted(bad):
    row = read(snapshot(HOST | bad))["data"][0]
    assert row["availability"] == row["freshness"] == "unknown"


def test_old_snapshot_and_source_states():
    for version in (1, 3, True):
        assert (
            read(snapshot(HOST | {"schema_version": version}))["data"][0]["availability"]
            == "unknown"
        )
    for key in ("observed_at", "stale_after_seconds"):
        old = HOST.copy()
        del old[key]
        assert read(snapshot(old))["data"][0]["availability"] == "unknown"
    for status, expected in [("unknown", "unknown"), ("stopped", "offline"), ("online", "online")]:
        data = snapshot(HOST | {"online_status": status, "stop_requested": True})
        row = read(data)["data"][0]
        assert row["availability"] == expected
        assert row["host"]["online_status"] == status
        assert not row["host"]["accepting"]
        assert row["host"]["execution_state"] == "running"


def test_recovery_and_isolation():
    data = snapshot(HOST)
    data["workers"].append({"project_id": "other", "agent_id": "worker-a", "host": {}})
    assert read(data, scope={"other"})["error"] == "forbidden"
    assert read(data, 11)["data"][0]["availability"] == "unknown"
    data["workers"][0]["host"] = HOST | {"observed_at": T + 11}
    assert read(data, 11)["data"][0]["availability"] == "unknown"
    data["workers"][0]["host"] = HOST | {"observed_at": T + 12, "heartbeat_at": T + 12}
    assert read(data, 12)["data"][0]["availability"] == "online"
    for mismatch in [
        {"project": "other"},
        {"worker": "other"},
        {"current": {"task_id": "/private", "run_id": "a" * 64}},
    ]:
        assert read(snapshot(HOST | mismatch))["error"] == "invalid_snapshot"


def test_worker_host_demo_samples_through_read_api(tmp_path):
    from runpy import run_path

    from madk_core.read_access import Authority, Grant, ReadAPI

    demo = run_path(str(SCHEMA.parents[2] / "examples/worker-host/demo.py"))
    samples = demo["heartbeat_samples"](tmp_path)
    now = datetime.fromtimestamp(samples["online"]["observed_at"], UTC)
    auth = Authority(leaders={"demo": "leader"}, clock=lambda: now)
    auth.provision("leader", Grant("leader", frozenset({"demo"})))
    session = auth.issue("leader", ttl=timedelta(minutes=1))
    source = snapshot(samples["online"])
    api = ReadAPI(auth, source)
    request = {"method": "GET", "project_id": "demo", "resource": "workers"}
    for label, availability in [
        ("online", "online"),
        ("paused", "online"),
        ("age_10_seconds", "online"),
        ("age_11_seconds", "unknown"),
        ("stopped", "offline"),
        ("reconnected", "online"),
    ]:
        sample = samples[label]
        now = datetime.fromtimestamp(sample["observed_at"], UTC)
        source["workers"][0]["host"] = sample
        response = api.read(request, session=session)
        validator.validate(response)
        worker = response["data"][0]
        assert worker["availability"] == availability
        assert worker["host"]["accepting"] == sample["accepting"]
        assert worker["assignment_id"] is None
        for slot in ("current", "reserved"):
            task = sample[slot]
            assert worker["host"][slot] == (
                {k: task[k] for k in ("task_id", "run_id")} if task else None
            )
        leases = api.read({**request, "resource": "assignments"}, session=session)
        assert leases["data"][0]["lease_status"] == "held"
