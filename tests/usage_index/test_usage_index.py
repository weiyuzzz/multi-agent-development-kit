import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

from madk_core.engine import ProtocolEngine
from madk_core.enums import SessionStatus
from madk_core.errors import ConflictError
from madk_core.models import Account, OwnershipEvent, ProjectAgent, ProjectRuntime, Session
from madk_core.usage_index import UsageIndex

ROOT = Path(__file__).resolve().parents[2]
NOW = "2026-02-03T10:00:00Z"


def event(project, revision, kind, aggregate, key, **payload):
    return (
        revision,
        OwnershipEvent(
            event_id=f"event-{revision}",
            event_type=kind,
            project_id=project,
            aggregate_type=aggregate,
            aggregate_id=key,
            actor_id="leader",
            occurred_at=NOW,
            recorded_at=NOW,
            idempotency_key=f"event-key-{revision}",
            expected_revision=revision - 1,
            payload=payload,
        ).to_dict(),
    )


def started(project, *, first=1, session="session", lease="lease", assignment="assignment"):
    return [
        event(
            project,
            first,
            "session.registered",
            "session",
            session,
            account_id="shared",
            agent_id=session,
        ),
        event(
            project,
            first + 1,
            "assignment.started",
            "assignment",
            assignment,
            session_id=session,
            lease_id=lease,
        ),
    ]


def ingest(index, project, events, head, snapshot=None):
    index.ingest(project, events, through_revision=head, synced_at=NOW, snapshot=snapshot)


def report(index, project=None):
    return index.report(generated_at=NOW, project=project)


def active(index, project=None):
    return report(index, project)["usage"]["active_usage"]


def test_cross_project_parallel_and_distinct_same_project_conflict(tmp_path):
    index = UsageIndex(tmp_path / "index.db")
    ingest(index, "alpha", started("alpha"), 2)
    ingest(index, "beta", started("beta"), 2)
    assert [row["project_id"] for row in active(index)] == ["alpha", "beta"]
    assert not report(index)["findings"]
    ingest(index, "alpha", started("alpha", first=3, session="s2", lease="l2", assignment="a2"), 4)
    scoped = report(index, "alpha")
    assert [row["project_id"] for row in scoped["projects"]] == ["alpha"]
    assert [row["lease_id"] for row in scoped["usage"]["active_usage"]] == ["l2", "lease"]
    assert scoped["findings"] == [
        {
            "code": "multiple_active_leases",
            "project_id": "alpha",
            "account_id": "shared",
            "lease_ids": ["l2", "lease"],
        }
    ]
    assert not report(index, "beta")["findings"]
    protocol = json.loads((ROOT / "schemas/account-usage-snapshot.schema.json").read_text())
    schema = json.loads((ROOT / "schemas/usage-index/report.schema.json").read_text())
    registry = Registry().with_resource(protocol["$id"], Resource.from_contents(protocol))
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema, registry=registry, format_checker=FormatChecker()).validate(scoped)


def test_reservations_disconnect_and_quota_never_release_and_gap_defers_release(tmp_path):
    database = tmp_path / "index.db"
    index = UsageIndex(database)
    prefix = [
        *started("alpha"),
        event("alpha", 3, "assignment.reserved", "assignment", "next", session_id="session"),
        event("alpha", 4, "session.status_changed", "session", "session", status="unknown"),
        event("alpha", 5, "quota.observed", "account", "shared", confidence="unknown"),
    ]
    middle = event("alpha", 6, "assignment.pr_created", "assignment", "assignment")
    release = event(
        "alpha",
        7,
        "lease.released",
        "execution_lease",
        "lease",
        assignment_id="assignment",
        reason="pr_created",
    )
    ingest(index, "alpha", prefix, 5)
    assert [(row["assignment_id"], row["lease_id"]) for row in active(index)] == [
        ("assignment", "lease")
    ]
    ingest(index, "alpha", [release], 7)
    gap = report(index)
    assert (gap["projects"][0]["cursor"], gap["projects"][0]["status"]) == (5, "gap")
    assert len(gap["usage"]["active_usage"]) == 1
    index.mark_unavailable("alpha")

    resumed = UsageIndex(database)
    ingest(resumed, "alpha", prefix, 5)  # Old replay does not mark the known head reachable.
    assert report(resumed)["projects"][0]["status"] == "offline"
    assert len(active(resumed)) == 1
    ingest(resumed, "alpha", [release, middle, *prefix], 7)
    assert report(resumed)["projects"][0]["cursor"] == 7
    assert not active(resumed)
    rebuilt = UsageIndex(tmp_path / "rebuilt.db")
    ingest(rebuilt, "alpha", [release, middle, *reversed(prefix)], 7)
    assert report(rebuilt) == report(resumed)


@pytest.mark.parametrize(
    ("kind", "key", "payload"),
    [
        ("lease.released", "other", {"assignment_id": "assignment", "reason": "handoff"}),
        ("lease.released", "lease", {"assignment_id": "other", "reason": "handoff"}),
        (
            "lease.released",
            "lease",
            {"assignment_id": "assignment", "stopped_session": "other", "reason": "handoff"},
        ),
        ("lease.released", "lease", {"assignment_id": "assignment"}),
        ("lease.release_requested", "lease", {"assignment_id": "assignment", "reason": "handoff"}),
    ],
)
def test_only_matching_terminal_release_ends_occupancy(tmp_path, kind, key, payload):
    index = UsageIndex(tmp_path / "index.db")
    ingest(
        index,
        "alpha",
        [*started("alpha"), event("alpha", 3, kind, "execution_lease", key, **payload)],
        3,
    )
    assert len(active(index)) == 1
    assert bool(report(index)["findings"]) == (kind == "lease.released")


def test_conflicting_event_batch_rolls_back_and_duplicate_import_is_idempotent(tmp_path):
    index = UsageIndex(tmp_path / "index.db")
    prefix = started("alpha")
    ingest(index, "alpha", prefix, 2)
    before = report(index)
    ingest(index, "alpha", reversed(prefix), 2)
    assert report(index) == before
    new = event("alpha", 3, "session.status_changed", "session", "session", status="unknown")
    conflict = (2, dict(prefix[-1][1], payload={"other": "event"}))
    with pytest.raises(ConflictError):
        ingest(index, "alpha", [new, conflict], 3)
    assert report(index) == before
    ingest(index, "alpha", [], 3)
    assert report(index)["projects"][0]["cursor"] == 2
    with pytest.raises(ValueError, match="different project"):
        ingest(index, "alpha", started("beta"), 2)


def test_legacy_empty_project_snapshot_from_init_can_be_imported(tmp_path):
    index = UsageIndex(tmp_path / "index.db")
    ingest(index, "alpha", [], 0, {"schema_version": "1.0", "revision": 0, "assignments": []})
    assert report(index)["projects"][0]["status"] == "current"
    assert active(index) == []


def test_snapshot_only_enriches_positive_identity_at_reconciled_anchor(tmp_path):
    index = UsageIndex(tmp_path / "index.db")
    start = event(
        "alpha",
        1,
        "assignment.started",
        "assignment",
        "assignment",
        session_id="session",
        lease_id="lease",
    )
    tail = event("alpha", 2, "session.status_changed", "session", "session", status="unknown")
    snapshot = {
        "schema_version": "1.0",
        "project_id": "alpha",
        "through_revision": 2,
        "event_count": 2,
        "last_event_id": "event-2",
        "source_storage_version": "2.0",
        "state": {
            "leases": [
                {
                    "project_id": "alpha",
                    "lease_id": "lease",
                    "assignment_id": "assignment",
                    "session_id": "session",
                    "account_id": "shared",
                    "agent_id": "worker",
                    "status": "released",
                }
            ]
        },
    }
    ingest(index, "alpha", [start], 2, snapshot)
    assert report(index)["findings"][0]["code"] == "unresolved_start"
    ingest(index, "alpha", [tail], 2)
    assert active(index)[0]["account_id"] == "shared"
    snapshot["state"]["leases"] = []
    snapshot["through_revision"] = snapshot["event_count"] = 3
    snapshot["last_event_id"] = "wrong"
    other = event("alpha", 3, "session.status_changed", "session", "session", status="ended")
    ingest(index, "alpha", [other], 3, snapshot)
    assert len(active(index)) == 1
    assert report(index)["findings"][0]["code"] == "snapshot_anchor_mismatch"


def test_conflicting_snapshot_identity_keeps_known_occupancy(tmp_path):
    index = UsageIndex(tmp_path / "index.db")
    snapshot = {
        "schema_version": "1.0",
        "project_id": "alpha",
        "revision": 2,
        "leases": [
            {
                "lease_id": "lease",
                "assignment_id": "assignment",
                "session_id": "session",
                "account_id": "different-account",
                "agent_id": "worker",
            }
        ],
    }
    ingest(index, "alpha", started("alpha"), 2)
    assert [row["account_id"] for row in active(index)] == ["shared"]
    ingest(index, "alpha", [], 2, snapshot)
    assert {row["account_id"] for row in active(index)} == {"shared", "different-account"}
    assert {finding["code"] for finding in report(index)["findings"]} == {
        "conflicting_snapshot_binding",
        "ambiguous_lease_identity",
    }


def test_replay_uses_existing_engine_events(tmp_path):
    engine = ProtocolEngine()
    engine.register_project(ProjectRuntime("alpha", "leader"))
    engine.add_account(Account("shared", "codex", "synthetic", "demo-account"))
    engine.add_member(ProjectAgent("alpha", "worker", "shared", "Demo Worker"))
    engine.register_session(Session("session", "alpha", "worker", "shared"), actor_id="worker")
    engine.set_session_status("session", SessionStatus.ACTIVE, actor_id="worker")
    assignment = engine.create_assignment(
        project_id="alpha",
        issue_ref="demo/app#1",
        agent_id="worker",
        session_id="session",
        acceptance_criteria=["review"],
        points=1,
        actor_id="leader",
    )
    engine.reserve_assignment(assignment.assignment_id, actor_id="leader")
    lease = engine.start_assignment(assignment.assignment_id, actor_id="worker")
    events = [record.to_dict() for record in engine.events if record.project_id == "alpha"]
    index = UsageIndex(tmp_path / "index.db")
    ingest(index, "alpha", enumerate(events, 1), len(events))
    assert active(index)[0]["lease_id"] == lease.lease_id
    engine.create_pr(
        assignment.assignment_id, pr_url="https://example.test/pr/1", actor_id="worker"
    )
    events = [record.to_dict() for record in engine.events if record.project_id == "alpha"]
    ingest(index, "alpha", enumerate(events, 1), len(events))
    assert active(index)[0]["lease_id"] == lease.lease_id
    report = {
        "schema_version": "1.0",
        "assignment_id": assignment.assignment_id,
        "project_id": "alpha",
        "issue_ref": "demo/app#1",
        "from_session_id": "session",
        "checkpoint_commit": "a" * 40,
        "branch": "test",
        "base": "main",
        "pr_url": assignment.pr_url,
        "changed_files": ["file"],
        "remaining": [], "blockers": [],
        "acceptance_checklist": [{"id": "ac-1", "description": "review", "passes": True}],
        "completed": ["done"],
        "tests_run": [{"command": "test", "result": "passed"}],
    }
    engine.confirm_delivery(
        assignment.assignment_id,
        actor_id="leader",
        stopped_session="session",
        checkpoint="a" * 40,
        verified={
            "report": report,
            "pr": assignment.pr_url,
            "delivery_persisted": True,
            "lease_released": True,
        },
    )
    events = [record.to_dict() for record in engine.events if record.project_id == "alpha"]
    ingest(index, "alpha", enumerate(events, 1), len(events))
    assert not active(index)


def test_cli_reads_exported_jsonl_without_rewriting_source(tmp_path):
    path = tmp_path / "source.jsonl"
    path.write_text("\n".join(json.dumps(item) for _, item in started("alpha")) + "\n")
    original = path.read_bytes()
    base = [sys.executable, "-m", "madk_core.usage_index", "--db", str(tmp_path / "index.db")]
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    subprocess.run(
        [*base, "ingest", "alpha", str(path), "--head", "2"], env=env, check=True, timeout=10
    )
    result = subprocess.run(
        [*base, "show", "--project", "alpha"],
        env=env,
        check=True,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert json.loads(result.stdout)["usage"]["active_usage"][0]["lease_id"] == "lease"
    assert path.read_bytes() == original


@pytest.mark.parametrize("order", [(1, 2), (2, 1)])
def test_head_observation_follows_revision_not_delivery_order(tmp_path, order):
    index = UsageIndex(tmp_path / "index.db")
    events = started("alpha")
    stamps = {1: "2026-02-03T10:20:00Z", 2: NOW}
    for head in order:
        index.ingest("alpha", events[:head], through_revision=head, synced_at=stamps[head])
    expected = "2026-02-03T10:00:00.000000Z"
    assert report(index)["projects"][0]["last_synced_at"] == expected
    assert active(index)[0]["last_synced_at"] == expected
    for stamp in ("2026-02-03T18:05:00+08:00", NOW):
        index.ingest("alpha", events, through_revision=2, synced_at=stamp)
    assert active(index)[0]["last_synced_at"] == "2026-02-03T10:05:00.000000Z"


def test_head_observation_survives_offline_gap_fill(tmp_path):
    index = UsageIndex(tmp_path / "index.db")
    events = started("alpha")
    ingest(index, "alpha", events[1:], 2)
    assert report(index)["projects"][0]["status"] == "gap"
    index.mark_unavailable("alpha")
    index.ingest("alpha", events[:1], through_revision=1, synced_at="2026-02-03T10:50:00Z")
    (project,) = report(index)["projects"]
    assert (project["status"], project["cursor"], project["head_revision"]) == ("offline", 2, 2)
    assert active(index)[0]["last_synced_at"] == "2026-02-03T10:00:00.000000Z"
    ingest(index, "alpha", events, 2)
    assert report(index)["projects"][0]["status"] == "current"


def test_head_observation_concurrent_projects_and_retries(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    path = tmp_path / "index.db"
    index = UsageIndex(path)
    gate = Barrier(4, timeout=15)

    def submit(project, head, minute):
        writer = UsageIndex(path)
        gate.wait()
        writer.ingest(
            project,
            started(project)[:head],
            through_revision=head,
            synced_at=f"2026-02-03T10:{minute}:00Z",
        )

    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = [
            pool.submit(submit, *args)
            for args in [("alpha", 2, 10), ("alpha", 2, 15), ("alpha", 1, 55), ("beta", 2, 35)]
        ]
        for job in jobs:
            job.result()
    assert [(p["project_id"], p["last_synced_at"]) for p in report(index)["projects"]] == [
        ("alpha", "2026-02-03T10:15:00.000000Z"),
        ("beta", "2026-02-03T10:35:00.000000Z"),
    ]
