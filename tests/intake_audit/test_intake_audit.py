import hashlib
import json
from pathlib import Path

import pytest

from madk_core.intake_audit.__main__ import evaluate, git, main

EXAMPLES = Path(__file__).resolve().parents[2] / "examples/project/.madk"
COMMIT = ("-c", "user.name=Fixture", "-c", "user.email=fixture@example.test", "commit")


@pytest.fixture
def fixture(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "--template=")
    path = root / ".madk"
    path.mkdir()
    config = (EXAMPLES / "project.yml").read_text()
    doc = json.loads((EXAMPLES / "assignments/assignment-packet.example.json").read_text())
    doc.update(
        assignment_id="test-assignment",
        preferred_worker_agent_id="worker",
        created_by_leader="codex-leader",
    )
    (path / "project.yml").write_text(config, encoding="utf-8")
    project = doc["project_id"]
    events = []

    def add(kind, aggregate, key, actor, payload):
        event = {
            "schema_version": "1.0",
            "event_id": f"ev-{len(events)}",
            "project_id": project,
            "event_type": kind,
            "aggregate_type": aggregate,
            "aggregate_id": key,
            "actor_id": actor,
            "expected_revision": len(events),
            "idempotency_key": f"{kind}:{key}",
            "payload": payload,
        }
        events.append(event)
        return event

    key = doc["assignment_id"]
    created = add(
        "assignment.created",
        "assignment",
        key,
        "codex-leader",
        {
            k: doc[k]
            for k in ("issue_ref", "branch", "assignment_type", "preferred_worker_agent_id")
        },
    )

    def write(name, data):
        target = path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(data), encoding="utf-8")

    def snapshot(*, missing=False):
        write(f"assignments/{key}.json", doc)
        write(
            "events/manifest.json",
            {
                "schema_version": "2.0",
                "storage_format": "partitioned-json",
                "project_id": project,
                "partitions": ["segment"],
                "active_partition_id": "segment",
                "next_partition_sequence": 2,
                "legacy_event_count": 0,
                "partition_size_limit_bytes": 256000,
            },
        )
        if not missing:
            write(
                "events/partitions/segment.json",
                {
                    "schema_version": "2.0",
                    "project_id": project,
                    "partition_id": "segment",
                    "first_revision": 1,
                    "state": "open",
                    "events": events,
                },
            )
        git(root, "add", ".")
        git(root, *COMMIT, "--allow-empty", "-m", "fixture")
        return git(root, "rev-parse", "HEAD").strip()

    return root, doc, created, events, add, write, snapshot


def result(root, rev, worker="worker"):
    return evaluate(root, rev, worker, "test-assignment")


def test_pinned_cli_and_read_only(fixture, capsys):
    root, _, _, _, _, _, snapshot = fixture
    rev = snapshot()
    (root / ".madk/project.yml").write_text("uncommitted", encoding="utf-8")
    before = git(root, "status", "--porcelain")
    assert (
        main(
            [
                "--project",
                str(root),
                "--revision",
                rev,
                "--worker",
                "worker",
                "--assignment-id",
                "test-assignment",
            ]
        )
        == 3
    )
    assert json.loads(capsys.readouterr().out) == {
        "status": "needs_live_check",
        "reason": "local_checks_matched",
    }
    assert git(root, "status", "--porcelain") == before
    git(root, *COMMIT, "--allow-empty", "-m", "move")
    assert result(root, rev)["reason"] == "stale_revision"


@pytest.mark.parametrize(
    ("fault", "worker", "status", "reason"),
    [
        ("none", "other", "blocked", "wrong_worker"),
        ("missing", "worker", "unknown", "missing_committed_evidence"),
        ("duplicate", "worker", "unknown", "event_replay_or_invalid_identity"),
        ("wrong_branch", "worker", "unknown", "assignment_event_conflict"),
        ("reserved", "worker", "blocked", "reserved_or_rework"),
        ("session_unknown", "worker", "unknown", "session_unknown"),
        ("started", "worker", "blocked", "assignment_not_new"),
    ],
)
def test_gate(fixture, fault, worker, status, reason):
    root, doc, created, events, add, _, snapshot = fixture
    if fault == "duplicate":
        events.append(dict(created, expected_revision=1))
    elif fault == "wrong_branch":
        created["payload"]["branch"] = "other"
    elif fault == "reserved":
        doc["assignment_type"] = created["payload"]["assignment_type"] = "reserved"
    elif fault == "session_unknown":
        add("session.registered", "session", "s", "worker", {"agent_id": "worker"})
        add("session.status_changed", "session", "s", "worker", {"status": "unknown"})
    elif fault == "started":
        add("assignment.started", "assignment", doc["assignment_id"], "worker", {})
    assert result(root, snapshot(missing=fault == "missing"), worker) == {
        "status": status,
        "reason": reason,
    }


def test_another_active_attempt_needs_reconciliation(fixture):
    root, _, created, _, add, _, snapshot = fixture
    add(
        "assignment.created",
        "assignment",
        "other",
        "codex-leader",
        dict(created["payload"], issue_ref="example-org/renovation-backend#99"),
    )
    assert result(root, snapshot()) == {
        "status": "unknown",
        "reason": "other_worker_assignment_unreconciled",
    }


@pytest.mark.parametrize("replacement", [False, True])
def test_verified_handoff_is_local_evidence_only(fixture, replacement):
    root, doc, created, events, add, write, snapshot = fixture
    report = json.loads((EXAMPLES / "handoffs/handoff-report.example.json").read_text())
    owner = "previous" if replacement else "worker"
    key = "previous-assignment" if replacement else doc["assignment_id"]
    report.update(
        assignment_id=key,
        project_id=doc["project_id"],
        branch=doc["branch"],
        issue_ref=doc["issue_ref"],
    )
    payload = {
        k: report[k]
        for k in ("handoff_id", "issue_ref", "branch", "checkpoint_commit", "from_session_id")
    }
    if replacement:
        events.clear()
        add(
            "assignment.created",
            "assignment",
            key,
            "codex-leader",
            dict(created["payload"], preferred_worker_agent_id=owner),
        )
    add("assignment.handed_off", "assignment", key, owner, payload)
    if replacement:
        add(
            "assignment.created",
            "assignment",
            doc["assignment_id"],
            "codex-leader",
            created["payload"],
        )
    write(f"handoffs/{report['handoff_id']}.json", report)
    assert result(root, snapshot())["status"] == ("needs_live_check" if replacement else "blocked")


@pytest.mark.parametrize(
    ("state", "status", "reason"),
    [
        ("delivered", "blocked", "delivered"),
        ("released", "blocked", "released"),
        ("conflict", "unknown", "release_conflict"),
    ],
)
def test_delivery_evidence(fixture, state, status, reason):
    root, doc, _, _, add, write, snapshot = fixture
    key = doc["assignment_id"]
    payload = {k: doc[k] for k in ("assignment_id", "issue_ref", "branch")}
    payload.update(
        from_session_id="s", checkpoint_commit="a" * 40, pr_url="https://example.test/pr/1"
    )
    report = dict(
        payload,
        project_id=doc["project_id"],
        schema_version="1.0",
        base="main",
        changed_files=["file"],
        completed=["done"],
        tests_run=[{"command": "test", "result": "ok"}],
    )
    write(f"deliveries/{key}.json", report)
    payload["report_sha256"] = hashlib.sha256(
        json.dumps(report, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    add("assignment.delivered", "assignment", key, "worker", payload)
    if state != "delivered":
        release = add(
            "lease.released",
            "execution_lease",
            f"delivery-{key}",
            "codex-leader",
            dict(
                payload,
                reason="pr_created",
                stopped_session="wrong" if state == "conflict" else "s",
            ),
        )
        release["idempotency_key"] = f"lease.released:{key}"
    assert result(root, snapshot()) == {"status": status, "reason": reason}
