import json

import pytest

from madk_core.errors import ConflictError
from madk_core.quota_sync import (
    build_quota_summaries,
    read_quota_summaries,
    write_quota_summaries,
)

NOW = "2026-12-13T20:00:00Z"


def obs(account="acct-1", value=10.0, observed="2026-12-13T19:00:00Z",
        reset="2026-12-14T00:00:00Z", oid="o1"):
    return {
        "observation_id": oid, "account_id": account, "project_id": "p",
        "session_id": "s", "source": "manual", "confidence": "reported",
        "unit": "percent", "value": value, "observed_at": observed,
        "received_at": observed, "reset_at": reset,
    }


def test_build_pause_hint_and_expiry():
    summaries = build_quota_summaries([obs()], {"acct-1", "acct-2"}, now=NOW)
    by_id = {s["account_id"]: s for s in summaries}
    assert by_id["acct-1"]["state"] == "known"
    assert by_id["acct-1"]["hint"] == "pause"
    assert by_id["acct-1"]["remaining_percent"] == 10.0
    assert by_id["acct-2"]["state"] == "unknown"
    expired = build_quota_summaries(
        [obs(reset="2026-12-13T19:30:00Z")], {"acct-1"}, now=NOW
    )[0]
    assert expired["state"] == "expired"
    assert expired["remaining_percent"] is None


def test_conflicting_same_time_is_conflict():
    summaries = build_quota_summaries(
        [obs(value=10.0, oid="o1"), obs(value=50.0, oid="o2")], {"acct-1"}, now=NOW
    )
    assert summaries[0]["state"] == "conflict"
    assert summaries[0]["hint"] == "verify"


def test_write_read_roundtrip_and_idempotent(tmp_path):
    target = tmp_path / ".madk" / "quota"
    summaries = build_quota_summaries([obs()], {"acct-1"}, now=NOW)
    written, unchanged = write_quota_summaries(target, summaries)
    assert written == ["acct-1"] and unchanged == []
    later = build_quota_summaries([obs()], {"acct-1"}, now="2026-12-13T21:00:00Z")
    written, unchanged = write_quota_summaries(target, later)
    assert written == [] and unchanged == ["acct-1"]
    read = read_quota_summaries(target, now=NOW)
    assert read["acct-1"]["remaining_percent"] == 10.0
    stale = read_quota_summaries(target, now="2026-12-15T00:00:00Z")
    assert stale["acct-1"]["state"] == "expired"
    assert stale["acct-1"]["remaining_percent"] is None


def test_write_refuses_older_observation(tmp_path):
    target = tmp_path / "quota"
    write_quota_summaries(target, build_quota_summaries([obs()], {"acct-1"}, now=NOW))
    older = build_quota_summaries(
        [obs(value=80.0, observed="2026-12-13T18:00:00Z", oid="o0")],
        {"acct-1"}, now=NOW,
    )
    with pytest.raises(ConflictError):
        write_quota_summaries(target, older)


def test_read_rejects_misplaced_file(tmp_path):
    target = tmp_path / "quota"
    write_quota_summaries(target, build_quota_summaries([obs()], {"acct-1"}, now=NOW))
    (target / "acct-1.json").rename(target / "other.json")
    with pytest.raises(ConflictError):
        read_quota_summaries(target, now=NOW)


def test_summary_file_matches_schema_fields(tmp_path):
    target = tmp_path / "quota"
    write_quota_summaries(target, build_quota_summaries([obs()], {"acct-1"}, now=NOW))
    row = json.loads((target / "acct-1.json").read_text())
    assert set(row) == {
        "schema_version", "account_id", "state", "remaining_percent", "observed_at",
        "reset_at", "confidence", "hint", "generated_at", "observation_count",
    }
