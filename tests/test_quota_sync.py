import json
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import jsonschema
import pytest

from madk_core import auto_worker
from madk_core.errors import ConflictError
from madk_core.quota_scheduling import suggest_schedule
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


def known(**changes):
    (row,) = build_quota_summaries([obs(value=80)], {"acct-1"}, now=NOW)
    return row | changes


@pytest.mark.parametrize(("changes", "expected"), [
    ({"reset_at": NOW}, "expired"),
    ({"reset_at": "2026-12-14T03:30:00+08:00"}, "expired"),
    ({"observed_at": "2026-12-13T15:00:00.000001-05:00"}, "conflict"),
    ({"observed_at": None}, "unverified"),
    ({"confidence": "unknown"}, "unverified"),
    ({"state": "unverified", "remaining_percent": None, "reset_at": None,
      "hint": "verify", "observed_at": "2026-12-13T20:00:00.000001Z"}, "conflict"),
])
def test_ineligible_snapshot_never_recommends_worker(tmp_path, changes, expected):
    path = tmp_path / "acct-1.json"
    original = json.dumps(known(**changes))
    path.write_text(original)
    row = read_quota_summaries(tmp_path, now=NOW)["acct-1"]
    assert row["state"] == expected and row["remaining_percent"] is None
    schedule = suggest_schedule([{"worker": "worker", "registration": "enabled", "quota": row}])
    assert schedule["verify"] and not schedule["available"] and not schedule["execution_authorized"]
    assert path.read_text() == original


def test_time_aliases_are_idempotent_and_older_offset_cannot_replace_newer(tmp_path):
    original = known()
    alias = known(observed_at="2026-12-14T03:00:00+08:00", reset_at="2026-12-13T19:00:00-05:00")
    path = tmp_path / "acct-1.json"
    path.write_text(json.dumps(alias))
    before = path.read_bytes()
    assert write_quota_summaries(tmp_path, [original]) == ([], ["acct-1"])
    with pytest.raises(ConflictError):
        write_quota_summaries(tmp_path, [known(observed_at="2026-12-14T03:59:59+09:00")])
    assert path.read_bytes() == before
    assert read_quota_summaries(tmp_path, now=NOW)["acct-1"]["remaining_percent"] == 80


@pytest.mark.parametrize("change", [
    {"remaining_percent": 5, "hint": "pause"}, {"reset_at": "2026-12-14T01:00:00Z"},
    {"confidence": "estimated"},
])
@pytest.mark.parametrize("reverse", [False, True])
def test_same_instant_conflict_survives_replay_until_new_observation(tmp_path, change, reverse):
    rows = [known(), known(observed_at="2026-12-13T14:00:00-05:00", **change)]
    if reverse:
        rows.reverse()
    write_quota_summaries(tmp_path, rows)
    assert write_quota_summaries(tmp_path, rows[:1]) == ([], ["acct-1"])
    row = read_quota_summaries(tmp_path, now=NOW)["acct-1"]
    assert row["state"] == "conflict" and row["hint"] == "verify"
    assert row["remaining_percent"] is None
    write_quota_summaries(tmp_path, [known(observed_at="2026-12-13T19:00:00.000001Z")])
    assert read_quota_summaries(tmp_path, now=NOW)["acct-1"]["state"] == "known"


def test_build_compares_absolute_times_without_changing_input():
    first = obs(value=80)
    second = obs(value=5, observed="2026-12-13T14:00:00-05:00", oid="o2")
    (row,) = build_quota_summaries([first, second], {"acct-1"}, now=NOW)
    assert row["state"] == "conflict" and row["remaining_percent"] is None
    assert second["observed_at"].endswith("-05:00")


def test_replay_cannot_revive_expired_summary(tmp_path):
    fresh = known()
    write_quota_summaries(tmp_path, [fresh])
    expired = build_quota_summaries([obs(value=80)], {"acct-1"}, now=fresh["reset_at"])
    write_quota_summaries(tmp_path, expired)
    assert write_quota_summaries(tmp_path, [fresh]) == ([], ["acct-1"])
    row = read_quota_summaries(tmp_path, now=NOW)["acct-1"]
    assert row["state"] == "expired" and row["remaining_percent"] is None


def test_offset_reset_is_valid_until_last_microsecond(tmp_path):
    reset = "2026-12-13T15:00:00.000001-05:00"
    write_quota_summaries(tmp_path, [known(reset_at=reset, remaining_percent=0)])
    row = read_quota_summaries(tmp_path, now=NOW)["acct-1"]
    assert row["remaining_percent"] == 0 and row["hint"] == "pause"
    assert read_quota_summaries(tmp_path, now=reset)["acct-1"]["state"] == "expired"


@pytest.mark.parametrize(("reset", "expected"), [(4102444800, 15), (946684800, None)])
def test_worker_probe_summary_matches_shared_schema_and_reads_old_confidence(
    tmp_path, monkeypatch, capsys, reset, expected,
):
    def call(method, params):
        if method == "account/read":
            return {"account": {"type": "chatgpt", "email": "probe@example.invalid"}}
        assert method == "account/rateLimits/read"
        return {"rateLimits": {"secondary": {"usedPercent": 85, "resetsAt": reset}}}

    server = SimpleNamespace(call=call)
    monkeypatch.setattr(auto_worker, "connect", lambda *a, **kw: nullcontext(server))
    args = SimpleNamespace(state_dir=tmp_path, device="worker", heartbeat_dir=tmp_path,
                           quota_snapshot=tmp_path / "quota")
    args.quota_snapshot.mkdir()
    unrelated = args.quota_snapshot / "other.json"
    unrelated.write_text("not this worker's summary")
    auto_worker.probe(args, "project", "acct-1")
    output = capsys.readouterr().out.strip()
    assert output == ("worker online 15 %" if expected is not None else "worker online expired")
    assert unrelated.read_text() == "not this worker's summary"
    path = args.quota_snapshot / "acct-1.json"
    row = json.loads(path.read_text())
    schema = Path(__file__).parents[1] / "schemas/quota-summary.schema.json"
    jsonschema.validate(row, json.loads(schema.read_text()))
    assert row["remaining_percent"] == expected
    assert row["hint"] == ("pause" if expected is not None else "verify")
    path.write_text(json.dumps(dict(row, confidence="high")))
    restored = read_quota_summaries(
        args.quota_snapshot, now=row["observed_at"], account_id="acct-1"
    )["acct-1"]
    assert restored == row


@pytest.mark.parametrize("field", ["observed_at", "received_at", "reset_at"])
def test_summary_rejects_inexact_time_before_resolving(field):
    row = obs() | {field: "2026-12-13T19:00:00.0000001Z"}
    with pytest.raises(ValueError, match="microsecond"):
        build_quota_summaries([row], {"acct-1"}, now=NOW)


@pytest.mark.parametrize("field", ["generated_at", "observed_at", "reset_at"])
def test_inexact_summary_not_accepted_by_schema_or_writer(tmp_path, field):
    write_quota_summaries(tmp_path, [known()])
    path = tmp_path / "acct-1.json"
    original = path.read_bytes()
    bad = known(**{field: "2026-12-13T19:00:00.0000001Z"})
    schema = Path(__file__).parents[1] / "schemas/quota-summary.schema.json"
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad, json.loads(schema.read_text()))
    with pytest.raises(ValueError, match="microsecond"):
        write_quota_summaries(tmp_path, [bad])
    assert path.read_bytes() == original
    path.write_text(json.dumps(bad))
    with pytest.raises(ValueError, match="microsecond"):
        read_quota_summaries(tmp_path, now=NOW)
