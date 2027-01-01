import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

from madk_core.event_store import JsonlEventStore
from madk_core.models import OwnershipEvent
from madk_core.registry_sync import PendingSyncError, RegistrySync
from madk_core.usage_index import UsageIndex

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "docs/registry-sync"
STAMP = "2026-02-01T10:20:00Z"


def fixture(project):
    return list(enumerate(JsonlEventStore(DEMO / "fixtures" / f"{project}.jsonl").read_all(), 1))


def event(project, revision, kind, aggregate, key, **payload):
    return revision, OwnershipEvent(
        event_id=f"{project}-evt-{revision}",
        event_type=kind,
        project_id=project,
        aggregate_type=aggregate,
        aggregate_id=key,
        actor_id="synthetic",
        occurred_at=STAMP,
        recorded_at=STAMP,
        idempotency_key=f"{project}-key-{revision}",
        expected_revision=revision - 1,
        payload=payload,
    ).to_dict()


def quota(revision, measurement, **extra):
    data = {
        "observation_id": f"synthetic-{revision}",
        "account_id": "shared-account",
        "session_id": "alpha-worker-session",
        "confidence": "reported",
        "source": "synthetic-test",
        "observed_at": "2026-02-01T10:10:00Z",
        "remaining_percent": measurement,
    }
    return event("alpha", revision, "quota.observed", "account", "shared-account", **(data | extra))


def push(sync, project, batch, head, *, timestamp=STAMP, snapshot=None):
    sync.enqueue(project, batch, through_revision=head, synced_at=timestamp, snapshot=snapshot)
    assert all(row["state"] == "applied" for row in sync.recover())


def view(sync, project="alpha"):
    return sync.report(project, generated_at=STAMP)


def percent(report):
    return next(row for row in report["quotas"] if row["unit"] == "percent")


def test_global_quota_selection_preserves_provenance_and_redacts_other_project(tmp_path):
    sync = RegistrySync(tmp_path)
    push(sync, "alpha", fixture("alpha")[:4], 4)
    push(sync, "beta", fixture("beta"), 7)
    report = view(sync)
    assert report["sync"]["last_synced_at"] == "2026-02-01T10:20:00.000000Z"
    assert report["members"] == [
        {
            "agent_id": "alpha-worker",
            "account_id": "shared-account",
            "status": "enabled",
        }
    ]
    assert percent(report) == {
        "account_id": "shared-account",
        "unit": "percent",
        "state": "known",
        "confidence": "measured",
        "source": "synthetic-adapter",
        "value": 64,
        "observed_at": "2026-02-01T10:01:00.000000Z",
        "received_at": "2026-02-01T10:02:00.000000Z",
    }
    tokens = next(row for row in report["quotas"] if row["unit"] == "tokens")
    assert (tokens["value"], tokens["confidence"], tokens["source"]) == (
        120,
        "estimated",
        "synthetic-adapter",
    )
    assert "beta" not in json.dumps(report)
    assert percent(view(sync, "beta"))["account_id"] == "beta-private"
    assert "alpha" not in json.dumps(view(sync, "beta"))
    validate_report(report)
    validate_report(view(sync, "missing"))


def validate_report(report):
    protocol = json.loads((ROOT / "schemas/account-usage-snapshot.schema.json").read_text())
    schema = json.loads((ROOT / "schemas/registry-sync/project-view.schema.json").read_text())
    registry = Registry().with_resource(protocol["$id"], Resource.from_contents(protocol))
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema, registry=registry, format_checker=FormatChecker())
    validator.validate(report)


def test_reset_time_round_trip_and_same_window_at_different_offsets(tmp_path):
    sync = RegistrySync(tmp_path)
    first = quota(4, 0, reset_at="2026-02-01T18:30:00+08:00")
    same = quota(5, 0, observation_id="synthetic-4", reset_at="2026-02-01T10:30:00Z")
    push(sync, "alpha", [*fixture("alpha")[:3], first, same], 5)
    report = view(RegistrySync(tmp_path))
    row = percent(report)
    assert row["reset_at"] == "2026-02-01T10:30:00.000000Z"
    assert row["state"] == "known" and row["value"] == 0
    validate_report(report)


@pytest.mark.parametrize("other", [{}, {"reset_at": "2026-02-01T11:30:00Z"}])
def test_inconsistent_reset_at_same_time_is_a_conflict(tmp_path, other):
    sync = RegistrySync(tmp_path)
    first = quota(4, 50, reset_at="2026-02-01T10:30:00Z")
    push(sync, "alpha", [*fixture("alpha")[:3], first, quota(5, 50, **other)], 5)
    row = percent(view(sync))
    assert row["state"] == "conflict" and row["value"] is None and "reset_at" not in row


@pytest.mark.parametrize(
    "reset",
    [
        None,
        "invalid",
        "2026-02-01T11:10:00",
        "2026-02-01T10:10:00Z",
        "2026-02-01T11:00:00+01:00",
        "2026-02-01T11:00:00+00:60",
        "2026-02-01T11:00:00.1234567Z",
    ],
)
def test_invalid_reset_is_not_queued_and_legacy_input_does_not_hide_leases(tmp_path, reset):
    sync = RegistrySync(tmp_path)
    bad = quota(4, 80, reset_at=reset)
    with pytest.raises(ValueError, match="reset"):
        sync.enqueue("alpha", [bad], through_revision=4, synced_at=STAMP)
    assert sync.recover() == []
    install_legacy_row(sync, tmp_path, bad)
    report = view(RegistrySync(tmp_path))
    assert percent(report)["state"] == "conflict" and percent(report)["value"] is None
    assert len(report["usage"]["active_usage"]) == 1
    validate_report(report)
    with pytest.raises(ValueError, match="reset"):
        sync.enqueue("alpha", [quota(4, 81, reset_at=reset)], through_revision=4, synced_at=STAMP)
    good = quota(5, 58, observed_at="2026-02-01T10:11:00Z")
    for _ in range(2):
        push(sync, "alpha", [*fixture("alpha")[:3], bad, good], 5)
        after = view(RegistrySync(tmp_path))
        assert after["sync"]["cursor"] == 5
        assert percent(after)["value"] == 58
        assert after["usage"]["active_usage"] == [
            dict(
                report["usage"]["active_usage"][0],
                project_revision=5,
                last_project_event_id="alpha-evt-5",
            )
        ]


def install_legacy_row(sync, tmp_path, bad):
    import sqlite3

    push(sync, "alpha", [*fixture("alpha")[:3], quota(4, 80)], 4)
    # Older versions stored the original JSON before stricter timestamp checks.
    db = sqlite3.connect(sync.path)
    try:
        with db:
            # A historical writer stored the same invalid reading in both databases.
            body = json.dumps(bad[1], sort_keys=True, separators=(",", ":"))
            db.execute("ATTACH DATABASE ? AS usage", (str(tmp_path / "usage.sqlite3"),))
            db.execute("UPDATE applied_events SET body=? WHERE revision=4", (body,))
            db.execute("UPDATE usage.events SET body=? WHERE revision=4", (body,))
    finally:
        db.close()


@pytest.mark.parametrize("field", ["observed_at", "received_at"])
def test_inexact_quota_rejected_and_legacy_retry_can_advance(tmp_path, field):
    sync = RegistrySync(tmp_path)
    clock = {"observed_at": "2026-02-01T10:10:00.123456Z", "received_at": STAMP}
    clock[field] = "2026-02-01T10:10:00.1234569Z"
    bad = quota(4, 45, **clock)
    with pytest.raises(ValueError, match="microsecond"):
        sync.enqueue("alpha", [*fixture("alpha")[:3], bad], through_revision=4, synced_at=STAMP)
    assert not sync.has_pending()
    install_legacy_row(sync, tmp_path, bad)
    sync = RegistrySync(tmp_path)
    for _ in range(2):
        push(sync, "alpha", [*fixture("alpha")[:3], bad], 4)
        report = view(sync)
        row = percent(report)
        assert row["state"] == "conflict"
        assert all(row[k] is None for k in ("source", "value", "observed_at", "received_at"))
        assert len(report["usage"]["active_usage"]) == 1
        validate_report(report)
    with pytest.raises(ValueError, match="microsecond"):
        sync.enqueue("alpha", [quota(4, 44, **clock)], through_revision=4, synced_at=STAMP)
    # A complete retry may bring an exact, strictly later reading.
    newer = quota(5, 44, observed_at="2026-02-01T18:10:00.123457+08:00")
    push(sync, "alpha", [*fixture("alpha")[:3], bad, newer], 5)
    latest = percent(view(RegistrySync(tmp_path)))
    assert (latest["state"], latest["value"]) == ("known", 44)
    assert latest["observed_at"] == "2026-02-01T10:10:00.123457Z"


def test_submicrosecond_clock_inversion_is_not_normalized_to_equality(tmp_path):
    sync = RegistrySync(tmp_path)
    observed = "2026-02-01T10:10:00.1234569Z"
    received = "2026-02-01T10:10:00.1234561Z"
    bad = quota(4, 45, observed_at=observed, received_at=received)
    with pytest.raises(ValueError, match="microsecond"):
        sync.enqueue("alpha", [bad], through_revision=4, synced_at=STAMP)
    with pytest.raises(ValueError, match="microsecond"):
        sync.enqueue("alpha", [quota(4, 45)], through_revision=4, synced_at=received)
    assert sync.recover() == []
    install_legacy_row(sync, tmp_path, bad)
    assert percent(view(sync))["state"] == "conflict"


def test_queue_gap_restart_duplicate_and_unknown_retains_usage(tmp_path):
    alpha = fixture("alpha")
    sync = RegistrySync(tmp_path)
    push(sync, "alpha", alpha[:4], 4)
    sync.enqueue_unavailable("alpha")
    with pytest.raises(PendingSyncError):
        view(sync)
    assert sync.recover()[0]["state"] == "applied"
    assert view(sync)["sync"]["status"] == "offline"
    sync.enqueue("alpha", alpha[5:], through_revision=7, synced_at=STAMP)
    sync = RegistrySync(tmp_path)
    assert sync.recover()[0]["state"] == "applied"
    assert view(sync)["sync"]["status"] == "gap"
    assert percent(view(sync))["value"] == 64
    push(sync, "alpha", [alpha[4], alpha[3], alpha[6]], 7)
    report = view(sync)
    assert percent(report)["value"] is None
    assert percent(report)["confidence"] == "unknown"
    assert len(report["usage"]["active_usage"]) == 1
    push(sync, "alpha", alpha, 7)
    assert view(sync) == report
    rebuilt = RegistrySync(tmp_path / "rebuild")
    push(rebuilt, "alpha", reversed(alpha), 7)
    assert view(rebuilt) == report


def test_defaults_and_numeric_zero_are_distinct_and_retry_keeps_first_receipt(tmp_path):
    sync = RegistrySync(tmp_path)
    prefix = fixture("alpha")[:3]
    push(sync, "alpha", prefix, 3)
    missing = view(sync)["quotas"][0]
    assert (missing["state"], missing["value"], missing["unit"]) == ("unknown", None, None)
    first = quota(4, 0)
    push(sync, "alpha", [first], 4)
    evidence = percent(view(sync))
    assert (evidence["state"], evidence["value"]) == ("known", 0)
    assert evidence["received_at"] == "2026-02-01T10:20:00.000000Z"
    push(sync, "alpha", [first], 4, timestamp="2026-02-01T10:30:00Z")
    repeat = quota(5, 0, observation_id="synthetic-4")
    push(sync, "alpha", [repeat], 5, timestamp="2026-02-01T10:40:00Z")
    assert percent(view(sync)) == evidence


@pytest.mark.parametrize("conflict", ["same-time", "clock", "reused-id"])
def test_quota_conflict_is_reported_without_guessing(conflict, tmp_path):
    sync = RegistrySync(tmp_path)
    prefix = fixture("alpha")[:3]
    first = quota(4, 20)
    if conflict == "same-time":
        second = quota(5, 40)
    elif conflict == "clock":
        second = quota(5, 40, observed_at="2026-02-01T10:30:00Z")
    else:
        second = quota(5, 40, observation_id="synthetic-4", observed_at="2026-02-01T10:15:00Z")
    push(sync, "alpha", [*prefix, first, second], 5)
    result = percent(view(sync))
    assert (result["state"], result["value"], result["source"]) == ("conflict", None, None)
    assert len(view(sync)["usage"]["active_usage"]) == 1


def test_removal_filters_scoped_members_without_changing_underlying_lease(tmp_path):
    sync = RegistrySync(tmp_path)
    push(sync, "alpha", fixture("alpha")[:4], 4)
    push(
        sync,
        "alpha",
        [event("alpha", 5, "membership.disabled", "project_agent", "alpha-worker")],
        5,
    )
    assert view(sync)["members"][0]["status"] == "disabled"
    push(
        sync,
        "alpha",
        [event("alpha", 6, "membership.retiring", "project_agent", "alpha-worker")],
        6,
    )
    assert view(sync)["members"][0]["status"] == "retiring"
    push(
        sync, "alpha", [event("alpha", 7, "membership.removed", "project_agent", "alpha-worker")], 7
    )
    report = view(sync)
    assert report["members"] == report["quotas"] == report["usage"]["active_usage"] == []
    usage = UsageIndex(tmp_path / "usage.sqlite3").report(generated_at=STAMP)["usage"]
    assert len(usage["active_usage"]) == 1


def test_conflicting_source_batch_does_not_poison_other_projects(tmp_path):
    sync = RegistrySync(tmp_path)
    alpha = fixture("alpha")
    push(sync, "alpha", alpha[:4], 4)
    original = view(sync)
    conflicting = (4, dict(alpha[3][1], payload=dict(alpha[3][1]["payload"], remaining_percent=80)))
    sync.enqueue("alpha", [alpha[4], conflicting], through_revision=5, synced_at=STAMP)
    sync.enqueue("beta", fixture("beta"), through_revision=7, synced_at=STAMP)
    assert [row["state"] for row in sync.recover()] == ["rejected", "applied"]
    assert view(sync)["sync"] == original["sync"]
    assert percent(view(sync))["value"] == 64
    assert view(sync, "beta")["members"]
    with pytest.raises(ValueError, match="confidence"):
        sync.enqueue(
            "alpha", [quota(5, 20, confidence="unknown")], through_revision=5, synced_at=STAMP
        )


def test_existing_usage_snapshot_and_release_evidence_pass_through(tmp_path):
    sync = RegistrySync(tmp_path)
    member = fixture("alpha")[0]
    start = event(
        "alpha",
        2,
        "assignment.started",
        "assignment",
        "alpha-task",
        session_id="alpha-worker-session",
        lease_id="alpha-lease",
    )
    snapshot = {
        "schema_version": "1.0",
        "project_id": "alpha",
        "revision": 2,
        "leases": [
            {
                "lease_id": "alpha-lease",
                "assignment_id": "alpha-task",
                "session_id": "alpha-worker-session",
                "agent_id": "alpha-worker",
                "account_id": "shared-account",
            }
        ],
    }
    push(sync, "alpha", [member, start], 2, snapshot=snapshot)
    assert view(sync)["usage"]["active_usage"][0]["lease_id"] == "alpha-lease"
    release = event(
        "alpha",
        3,
        "lease.released",
        "execution_lease",
        "alpha-lease",
        assignment_id="alpha-task",
        reason="handoff",
    )
    push(sync, "alpha", [release], 3)
    assert view(sync)["usage"]["active_usage"] == []
    assert view(sync)["quotas"][0]["state"] == "unknown"


def test_cli_import_and_recover_selected_project(tmp_path):
    all_events = DEMO / "fixtures" / "alpha.jsonl"
    original = all_events.read_bytes()
    base = [sys.executable, "-m", "madk_core.registry_sync", "--state-dir", str(tmp_path)]
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}

    def call(*args):
        return subprocess.run(
            [*base, *args], capture_output=True, text=True, env=env, check=True, timeout=10
        ).stdout

    assert json.loads(call("queue", "alpha", str(all_events), "--head", "7"))["state"] == "pending"
    assert json.loads(call("recover"))[0]["state"] == "applied"
    assert json.loads(call("show", "alpha"))["sync"]["cursor"] == 7
    assert all_events.read_bytes() == original


def test_demo_recovers_after_a_real_exit_between_database_commits():
    result = subprocess.run(
        [sys.executable, str(DEMO / "demo.py")],
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        capture_output=True,
        text=True,
        check=True,
        timeout=20,
    )
    assert "crash: reports wait" in result.stdout
    assert "full rebuild matches both resumed project views" in result.stdout
