import json

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from test_sync import ROOT, STAMP, event, fixture, push, view

from madk_core.registry_sync import PendingSyncError, RegistrySync
from madk_core.registry_sync.__main__ import main
from madk_core.usage_index import UsageIndex

SHARED = "shared-account"
HEADS = [("alpha", 7, "alpha-evt-7"), ("beta", 7, "beta-evt-7")]
SCHEMA = ROOT / "schemas/registry-sync/suspension-audit.schema.json"
VALIDATOR = Draft202012Validator(
    json.loads(SCHEMA.read_text(encoding="utf-8")), format_checker=FormatChecker()
)


def audit(sync, heads=HEADS, at=STAMP):
    result = sync.suspension_audit(SHARED, heads, generated_at=at)
    VALIDATOR.validate(result)
    assert result["advisory_only"] is True
    assert not any(
        secret in json.dumps(result)
        for secret in [SHARED, "-lease", "worker", "-task", "-evt-", "session", "clearance"]
    )
    return result


def release(project, revision):
    return event(
        project,
        revision,
        "lease.released",
        "execution_lease",
        f"{project}-lease",
        reason="stopped",
        assignment_id=f"{project}-task",
        stopped_session=f"{project}-worker-session",
    )


@pytest.mark.parametrize("marker", ["reserved_key", "delivery", "handoff"])
def test_managed_receipt_cannot_clear_explicit_lease_without_created(tmp_path, marker):
    sync = RegistrySync(tmp_path)
    data = fixture("alpha")[:3]
    receipt = release("alpha", 4)
    if marker == "reserved_key":
        receipt[1]["idempotency_key"] = "lease.released:alpha-task"
    else:
        lease = f"{marker}-alpha-task"
        data[2][1]["payload"]["lease_id"] = lease
        receipt[1]["aggregate_id"] = lease
    push(sync, "alpha", data, 3)
    push(sync, "alpha", [receipt], 4)

    reopened = RegistrySync(tmp_path)
    result = audit(reopened, [("alpha", 4, "alpha-evt-4")])
    assert result["status"] == "blocked"
    project = result["projects"][0]
    assert project["known_held"] == 1
    assert set(project["reasons"]) == {"index_finding", "lease_held"}
    findings = UsageIndex(tmp_path / "usage.sqlite3").report()["findings"]
    assert [item["code"] for item in findings] == ["unmatched_release"]


def test_removed_member_held_in_two_projects_then_separate_releases(tmp_path):
    sync = RegistrySync(tmp_path)
    for project, head, _ in HEADS:
        push(sync, project, fixture(project), head)
    assert [r["known_held"] for r in audit(sync)["projects"]] == [1, 1]
    removed = event("alpha", 8, "membership.removed", "project_agent", "alpha-worker")
    push(sync, "alpha", [removed], 8)
    assert view(sync)["usage"]["active_usage"] == []
    heads = [("alpha", 8, "alpha-evt-8"), HEADS[1]]
    assert audit(sync, heads)["projects"][0]["reasons"] == ["lease_held"]
    push(sync, "beta", [release("beta", 8)], 8)
    heads[1] = ("beta", 8, "beta-evt-8")
    partial = audit(sync, heads)
    assert partial["status"] == "blocked"
    assert [r["known_held"] for r in partial["projects"]] == [1, 0]
    push(sync, "alpha", [release("alpha", 9)], 9)
    heads[0] = ("alpha", 9, "alpha-evt-9")
    report = audit(sync, heads)
    assert report["status"] == "review_required"
    push(sync, "alpha", [release("alpha", 9)], 9)
    assert audit(RegistrySync(tmp_path), heads) == report
    assert not (tmp_path / "clearance.json").exists()


def test_gap_offline_recovery_and_pending_job(tmp_path):
    sync = RegistrySync(tmp_path)
    data = fixture("alpha")
    push(sync, "alpha", data[:4] + data[5:], 7)
    a, b = audit(sync)["projects"]
    assert set(a["reasons"]) == {"gap", "revision_mismatch", "lease_held"}
    assert b["reasons"] == ["unseen"]
    sync.enqueue_unavailable("alpha")
    with pytest.raises(PendingSyncError):
        audit(sync)
    sync.recover()
    assert "offline" in audit(sync)["projects"][0]["reasons"]
    push(sync, "alpha", [data[4]], 7)
    assert audit(sync)["projects"][0]["reasons"] == ["lease_held"]
    assert "unlisted" in audit(sync, HEADS[1:])["projects"][0]["reasons"]


@pytest.mark.parametrize(
    ("at", "reason"),
    [
        ("2026-02-01T10:19:59Z", "future"),
        ("2026-02-01T10:35:00Z", None),
        ("2026-02-01T10:35:01Z", "stale"),
    ],
)
def test_freshness_after_release(tmp_path, at, reason):
    sync = RegistrySync(tmp_path)
    push(sync, "alpha", fixture("alpha") + [release("alpha", 8)], 8)
    report = audit(sync, [("alpha", 8, "alpha-evt-8")], at)
    assert report["projects"][0]["reasons"] == ([reason] if reason else [])
    assert report["status"] == ("blocked" if reason else "review_required")


def test_anchor_change_rejected_input_and_ambiguous_lease(tmp_path):
    sync = RegistrySync(tmp_path)
    data = fixture("alpha")
    data[1][1]["payload"].pop("agent_id")
    push(sync, "alpha", data, 7)
    sync.enqueue("alpha", fixture("alpha"), through_revision=7, synced_at=STAMP)
    assert sync.recover()[0]["state"] == "rejected"
    result = audit(sync, [("alpha", 7, "other")])
    assert set(result["projects"][0]["reasons"]) == {
        "anchor_mismatch",
        "index_finding",
        "rejected_input",
    }
    assert result["status"] == "blocked"


@pytest.mark.parametrize(
    "heads",
    [
        [],
        HEADS * 2,
        [("alpha", True, "one")],
        [("alpha", 1, "")],
        [("_global", 1, "one")],
    ],
)
def test_reject_incomplete_inputs(tmp_path, heads):
    with pytest.raises(ValueError):
        audit(RegistrySync(tmp_path), heads)


def test_cli_does_not_create_missing_state(tmp_path, capsys):
    root = tmp_path / "new"
    args = ["--state-dir", str(root), "audit-suspension", SHARED, "--expect", "alpha", "7", "tip"]
    with pytest.raises(SystemExit):
        main(args)
    assert not root.exists()
    push(RegistrySync(root), "alpha", fixture("alpha"), 7)
    assert main(args) == 1
    obj = json.loads(capsys.readouterr().out)
    VALIDATOR.validate(obj)
    assert "anchor_mismatch" in obj["projects"][0]["reasons"]


def test_head_observation_is_not_renewed_by_recovered_prefix(tmp_path):
    sync = RegistrySync(tmp_path)
    events = fixture("alpha") + [release("alpha", 8)]
    heads = [("alpha", 8, "alpha-evt-8")]
    push(sync, "alpha", events, 8)
    now = "2026-02-01T10:35:01Z"
    sync.enqueue("alpha", events[:7], through_revision=7, synced_at=now)
    restored = RegistrySync(tmp_path)
    assert restored.recover()[0]["state"] == "applied"
    assert audit(restored, heads, "2026-02-01T10:35:00Z")["status"] == "review_required"
    expired = audit(restored, heads, now)
    assert expired["status"] == "blocked"
    assert expired["projects"][0]["reasons"] == ["stale"]
    assert expired["projects"][0]["known_held"] == 0
    push(restored, "alpha", events, 8, timestamp=now)
    assert audit(restored, heads, now)["status"] == "review_required"
