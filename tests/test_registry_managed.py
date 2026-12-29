"""End-to-end offline projection of the supervised adapter's own event format."""

import json
from copy import deepcopy
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from test_goal_lifecycle import LEADER, SHA, WORKER, A, release, submit
from test_goal_lifecycle import managed as managed_fixture
from test_leader_transfer import stopped as stopped_fixture

from madk_core import leader_host
from madk_core.models import utc_now
from madk_core.registry_sync import RegistrySync
from madk_core.usage_index import UsageIndex

managed = managed_fixture
stopped = stopped_fixture
SCHEMA = Path("schemas/registry-sync/suspension-audit.schema.json")
VALIDATOR = Draft202012Validator(json.loads(SCHEMA.read_text()))


@pytest.fixture
def delivery(managed):
    adapter, args = managed
    key = leader_host.cycle(adapter, LEADER, args)["assignment_id"]
    submit(adapter, adapter.get_assignment_packet(A, key), "offline-run", WORKER)
    release(adapter, key, "offline-run")
    return adapter.read_events()


def ingest(sync, events, *, skip=None):
    project = events[0]["project_id"]
    batch = [(n, e) for n, e in enumerate(events, 1) if n != skip]
    sync.enqueue(project, batch, through_revision=len(events), synced_at=utc_now())
    assert sync.recover()[0]["state"] == "applied"
    return project, len(events), events[-1]["event_id"]


def audit(sync, *heads):
    result = sync.suspension_audit("codex-worker-account", heads, generated_at=utc_now())
    VALIDATOR.validate(result)
    assert result["advisory_only"] is True
    assert not any(
        value in json.dumps(result)
        for value in ("offline-run", "worker-a", "asg_", "codex-worker-account", "https://")
    )
    return result


def test_delivery_prefix_gap_offline_release_and_rebuild(delivery, tmp_path):
    root = tmp_path / "audit"
    sync = RegistrySync(root)
    for count in (1, 2, 3):
        head = ingest(sync, delivery[:count])
        result = audit(sync, head)
        assert result["status"] == "blocked"
        assert result["projects"][0]["reasons"] == ["assignment_review"]
        assert result["projects"][0]["known_held"] == 0
    sync.enqueue_unavailable(head[0])
    sync.recover()
    assert set(audit(sync, head)["projects"][0]["reasons"]) == {"offline", "assignment_review"}
    for folder in (root, tmp_path / "rebuild"):
        current = RegistrySync(folder)
        head = ingest(current, delivery, skip=3)
        if folder != root:
            assert {"gap", "assignment_review"} <= set(
                audit(current, head)["projects"][0]["reasons"]
            )
        for _ in range(2):
            head = ingest(current, delivery)
            assert audit(current, head)["status"] == "review_required"
            report = UsageIndex(folder / "usage.sqlite3").report()
            assert report["findings"] == [] and report["usage"]["active_usage"] == []


def test_handoff_requires_matching_release_and_keeps_other_project_blocked(stopped, tmp_path):
    adapter, args, report = stopped
    sync = RegistrySync(tmp_path / "audit")
    events = adapter.read_events()
    before = ingest(sync, events)
    other = ingest(sync, [dict(events[0], project_id="other")])
    assert all(
        "assignment_review" in row["reasons"] for row in audit(sync, before, other)["projects"]
    )
    adapter.release_handoff(
        args.handoff_id,
        stopped_session=report["from_session_id"],
        checkpoint=SHA,
        actor_credential=LEADER,
    )
    after = ingest(sync, adapter.read_events())
    result = audit(sync, after, other)
    assert result["status"] == "blocked"
    reasons = {row["project_id"]: row["reasons"] for row in result["projects"]}
    assert reasons == {after[0]: [], "other": ["assignment_review"]}


@pytest.mark.parametrize(
    "problem",
    [
        "wrong_leader",
        "wrong_worker",
        "session",
        "checkpoint",
        "branch",
        "order",
        "report",
        "duplicate",
        "reservation",
        "missing_registration",
        "handoff_instead",
    ],
)
def test_incomplete_or_conflicting_managed_history(delivery, tmp_path, problem):
    start, session, proof, end = delivery
    if problem == "wrong_leader":
        end["actor_id"] = "another"
    elif problem == "wrong_worker":
        proof["actor_id"] = "another"
    elif problem == "session":
        end["payload"]["stopped_session"] = "another"
    elif problem == "checkpoint":
        end["payload"]["checkpoint_commit"] = "b" * 40
    elif problem == "branch":
        start["payload"]["branch"] = "different"
    elif problem == "order":
        delivery[1], delivery[2] = delivery[2], delivery[1]
    elif problem == "report":
        proof["payload"]["report_sha256"] = "wrong"
        end["payload"]["report_sha256"] = "wrong"
    elif problem == "duplicate":
        delivery.append(dict(end, event_id="extra", idempotency_key="extra"))
    elif problem == "reservation":
        start["payload"]["assignment_type"] = "reserved"
    elif problem == "missing_registration":
        session["payload"].pop("account_id")
    elif problem == "handoff_instead":
        end["aggregate_id"] = "handoff-" + start["aggregate_id"]
    for e in delivery:
        e.pop("expected_revision", None)
    sync = RegistrySync(tmp_path / "audit")
    result = audit(sync, ingest(sync, delivery))
    assert result["status"] == "blocked"
    assert "assignment_review" in result["projects"][0]["reasons"]


def test_explicit_leases_and_unrelated_findings_survive_managed_release(delivery, tmp_path):
    explicit = deepcopy(delivery[0])
    explicit.update(
        event_type="assignment.started",
        aggregate_id="classic",
        event_id="start",
        idempotency_key="start",
        payload={"lease_id": "classic-lease", "session_id": "offline-run"},
    )
    wrong = dict(
        delivery[-1],
        event_id="orphan",
        idempotency_key="orphan",
        aggregate_id="orphan",
        payload={"assignment_id": "no-such-task", "reason": "stopped"},
    )
    for event in (explicit, wrong):
        event.pop("expected_revision", None)
    sync = RegistrySync(tmp_path / "audit")
    result = audit(sync, ingest(sync, [*delivery, explicit, wrong]))
    assert result["projects"][0]["known_held"] == 1
    assert set(result["projects"][0]["reasons"]) == {"index_finding", "lease_held"}


def test_supervised_receipt_does_not_clear_colliding_explicit_lease(delivery, tmp_path):
    created, session, proof, end = delivery
    started = dict(
        created,
        event_type="assignment.started",
        event_id="explicit",
        idempotency_key="explicit",
        payload={"lease_id": end["aggregate_id"], "session_id": session["aggregate_id"]},
    )
    for e in [*delivery, started]:
        e.pop("expected_revision", None)
    sync = RegistrySync(tmp_path / "audit")
    head = ingest(sync, [created, session, started, proof, end])
    result = audit(sync, head)["projects"][0]
    assert result["known_held"] == 1
    assert set(result["reasons"]) == {"assignment_review", "index_finding", "lease_held"}


def test_delivery_then_new_assignment_preserves_only_pending_review(delivery, tmp_path):
    root = tmp_path / "audit"
    sync = RegistrySync(root)
    created = dict(
        delivery[0],
        aggregate_id="next",
        event_id="next",
        idempotency_key="assignment:next:published",
    )
    created.pop("expected_revision", None)
    head = ingest(sync, [*delivery, created])
    assert audit(sync, head)["projects"][0]["reasons"] == ["assignment_review"]
    report = UsageIndex(root / "usage.sqlite3").report()
    assert report["findings"] == [
        {"code": "assignment_review", "project_id": head[0], "assignment_id": "next"}
    ]
    protocol = json.loads(Path("schemas/account-usage-snapshot.schema.json").read_text())
    schema = json.loads(Path("schemas/usage-index/report.schema.json").read_text())
    registry = Registry().with_resource(protocol["$id"], Resource.from_contents(protocol))
    Draft202012Validator(schema, registry=registry).validate(report)
