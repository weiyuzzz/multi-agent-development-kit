"""Contract alignment between monitoring v1 (#56), web read API (#27)
and the real-data dashboard snapshot (#176).

These tests pin the shared surface so the three layers cannot drift:
resource names, response envelope, error codes and ID field names.
"""

import json
from pathlib import Path

from madk_core.monitoring import query
from madk_core.monitoring.__main__ import NOW, SNAPSHOT

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((ROOT / "schemas/monitoring/response.schema.json").read_text())
RESOURCES = ("summary", "workers", "assignments", "sessions")


def _query(resource, **kwargs):
    return query(
        SNAPSHOT, "demo", resource, as_of=NOW,
        authorized_projects={"demo"}, **kwargs,
    )


def test_envelope_keys_are_stable_across_resources():
    for resource in RESOURCES:
        result = _query(resource)
        assert set(result) == {
            "schema_version", "project_id", "as_of", "resource", "data",
        }
        assert result["schema_version"] == "1.0"
        assert result["resource"] == resource


def test_schema_defs_cover_every_resource():
    defs = SCHEMA["$defs"]
    for resource in RESOURCES:
        assert resource in defs, f"schema missing $defs/{resource}"


def test_error_envelope_and_codes():
    cases = [
        (query(SNAPSHOT, "demo", "summary", as_of=NOW,
               authorized_projects=set()), "forbidden"),
        (query(SNAPSHOT, "demo", "nope", as_of=NOW,
               authorized_projects={"demo"}), "invalid_request"),
        (query(SNAPSHOT, "ghost", "summary", as_of=NOW,
               authorized_projects={"ghost"}), "not_found"),
        (query(None, "demo", "summary", as_of=NOW,
               authorized_projects={"demo"}), "invalid_snapshot"),
    ]
    for result, code in cases:
        assert result == {"schema_version": "1.0", "error": code}


def test_empty_project_returns_zero_counts_and_empty_lists():
    snapshot = {"projects": [{"project_id": "demo"}],
                "workers": [], "assignments": [], "sessions": []}
    summary = query(snapshot, "demo", "summary", as_of=NOW,
                    authorized_projects={"demo"})
    assert summary["data"] == {"workers": 0, "assignments": 0, "sessions": 0}
    for resource in RESOURCES[1:]:
        result = query(snapshot, "demo", resource, as_of=NOW,
                       authorized_projects={"demo"})
        assert result["data"] == []


def test_id_field_names_match_web_layers():
    workers = _query("workers")["data"]
    assert workers and all("agent_id" in row for row in workers)
    assignments = _query("assignments")["data"]
    assert assignments and all(
        "assignment_id" in row and "agent_id" in row for row in assignments
    )
    sessions = _query("sessions")["data"]
    assert sessions and all("session_id" in row for row in sessions)
    for rows in (workers, assignments, sessions):
        for row in rows:
            assert not any(
                key in row
                for key in ("credential", "token", "path", "log")
            )
