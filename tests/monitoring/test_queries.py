import json
from copy import deepcopy
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from madk_core.monitoring import query
from madk_core.monitoring.__main__ import NOW, SNAPSHOT, demo

SCHEMA = Path(__file__).resolve().parents[2] / "schemas/monitoring/response.schema.json"
validator = Draft202012Validator(
    json.loads(SCHEMA.read_text(encoding="utf8")), format_checker=FormatChecker()
)


def read(snapshot, resource="summary", **options):
    args = {"as_of": NOW, "authorized_projects": {"demo"}, "project_id": "demo"}
    response = query(snapshot, resource=resource, **(args | options))
    validator.validate(response)
    return response


def test_demo_contract():
    validator.check_schema(validator.schema)
    for result in demo():
        validator.validate(result)
    result = read(SNAPSHOT, "workers")
    result["data"][0]["log"] = "excluded"
    assert not validator.is_valid(result)


@pytest.mark.parametrize("scope", [None, set(), {"other"}, "demo", {"demo", "*"}])
@pytest.mark.parametrize("resource", ["summary", "workers", "assignments", "sessions"])
def test_scope_precedes_lookup(scope, resource):
    assert read(None, resource, authorized_projects=scope) == {
        "schema_version": "1.0",
        "error": "forbidden",
    }
    assert query({}, "demo", resource, as_of=NOW)["error"] == "forbidden"


def test_empty():
    empty = {"projects": SNAPSHOT["projects"]}
    assert read(empty)["data"] == {"workers": 0, "assignments": 0, "sessions": 0}
    for name in ("workers", "assignments", "sessions"):
        assert read(empty, name)["data"] == []
    assert read(empty, "sessions", detail_id="none")["error"] == "not_found"
    assert read({})["error"] == "not_found"


def test_shared_ids_and_private_fields():
    mixed = deepcopy(SNAPSHOT)
    for rows in mixed.values():
        rows[0].update(raw_log="private", credential="private", path="/private/home")
        rows.extend([dict(rows[0]), dict(rows[0], project_id="other", status="bad")])
    mixed["sessions"].append(dict(mixed["sessions"][0], project_id="other", session_id="hidden"))
    before = deepcopy(mixed)
    for name in ("summary", "workers", "assignments", "sessions"):
        assert read(mixed, name, authorized_projects={"demo", "other"}) == read(SNAPSHOT, name)
    assert read(mixed, "sessions", detail_id="hidden")["error"] == "not_found"
    assert mixed == before


@pytest.mark.parametrize("control", ["pause_requested", "stopped"])
def test_observations_never_release(control):
    snapshot = deepcopy(SNAPSHOT)
    snapshot["sessions"][0]["control_status"] = control
    session = read(snapshot, "sessions", detail_id="session-1")["data"]
    assert session["freshness"] == "stale"
    assert session["control_status"] == control
    assert read(snapshot, "assignments", detail_id="attempt-1")["data"]["lease_status"] == "held"
    worker = read(snapshot, "workers")["data"][0]
    assert worker["quota_remaining_percent"] == "unknown"
    assert worker["availability"] == "online"
    later = read(snapshot, "workers", as_of="2026-01-01T12:04:00Z")["data"][0]
    assert later["availability"] == "unknown"
    assert later["assignment_id"] == "attempt-1"


def test_missing_observations_and_zero_quota():
    snapshot = deepcopy(SNAPSHOT)
    del snapshot["sessions"][0]["heartbeat_at"]
    del snapshot["assignments"][0]["lease_status"]
    snapshot["workers"][0]["quota_remaining_percent"] = 0
    assert read(snapshot, "sessions")["data"][0]["freshness"] == "unknown"
    assert read(snapshot, "assignments")["data"][0]["lease_status"] == "unknown"
    assert read(snapshot, "workers")["data"][0]["quota_remaining_percent"] == 0


def test_conflict_and_invalid_data():
    snapshot = deepcopy(SNAPSHOT)
    rows = snapshot["workers"]
    rows.append(dict(rows[0], membership="disabled"))
    assert read(snapshot)["error"] == "conflict"
    rows.pop()
    for invalid in [
        {"agent_id": "/private/home"},
        {"heartbeat_at": "2030-01-01T00:00:00Z"},
        {"quota_remaining_percent": True},
        {"availability": "private"},
    ]:
        snapshot["workers"] = [rows[0] | invalid]
        assert read(snapshot)["error"] == "invalid_snapshot"
    assert read(snapshot, as_of="2026-01-01")["error"] == "invalid_request"
    assert read(snapshot, "commands")["error"] == "invalid_request"
