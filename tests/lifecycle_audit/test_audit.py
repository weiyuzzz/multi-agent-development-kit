import hashlib
import json
from pathlib import Path

import pytest

from madk_core.lifecycle_audit import (
    CHECKPOINT_SHA,
    HEAD_BRANCH,
    HEAD_SHA,
    ISSUE,
    PR_URL,
    PROJECT,
    audit,
)

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def chain():
    files = {}
    events = []

    def add(kind, aggregate, key, actor, **payload):
        index = len(events)
        events.append(
            {
                "event_type": kind,
                "aggregate_type": aggregate,
                "aggregate_id": key,
                "actor_id": actor,
                "project_id": PROJECT,
                "schema_version": "1.0",
                "expected_revision": index,
                "event_id": f"e{index}",
                "idempotency_key": f"{kind}:{key}",
                "payload": payload,
            }
        )

    def example(path):
        return json.loads((REPO / "examples/project/.madk" / path).read_text())

    files["live-test-fixture.json"] = {
        "schema_version": "1.0",
        "fixture_type": "madk-live-project-fixture",
        "project_repository": "weiyuzzz/madk-live-project",
        "business_repository": ISSUE.split("#")[0],
    }
    for key, worker in (("one", "mac"), ("two", "windows")):
        fields = {
            "issue_ref": ISSUE,
            "branch": HEAD_BRANCH,
            "assignment_type": "active",
            "preferred_worker_agent_id": worker,
        }
        files[f"assignments/{key}.json"] = dict(
            example("assignments/assignment-packet.example.json"),
            **fields,
            project_id=PROJECT,
            assignment_id=key,
            created_by_leader="leader",
        )
        add("assignment.created", "assignment", key, "leader", **fields)
        add(
            "session.registered",
            "session",
            f"s-{worker}",
            worker,
            agent_id=worker,
            session_id=f"s-{worker}",
        )
        if key == "one":
            handoff = {
                "handoff_id": "handoff",
                "assignment_id": key,
                "project_id": PROJECT,
                "from_session_id": "s-mac",
                "branch": HEAD_BRANCH,
                "issue_ref": ISSUE,
                "checkpoint_commit": CHECKPOINT_SHA,
            }
            files["handoffs/handoff.json"] = dict(
                example("handoffs/handoff-report.example.json"), **handoff
            )
            add("assignment.handed_off", "assignment", key, "mac", **handoff)
    payload = {
        "assignment_id": "two",
        "from_session_id": "s-windows",
        "branch": HEAD_BRANCH,
        "issue_ref": ISSUE,
        "checkpoint_commit": HEAD_SHA,
        "pr_url": PR_URL,
    }
    doc = dict(
        payload,
        schema_version="1.0",
        project_id=PROJECT,
        base="main",
        changed_files=["private"],
        completed=["private"],
        tests_run=[{"command": "private", "result": "private"}],
    )
    files["deliveries/two.json"] = doc
    payload["report_sha256"] = hashlib.sha256(
        json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    add("assignment.delivered", "assignment", "two", "windows", **payload)
    add(
        "lease.released",
        "execution_lease",
        "delivery-two",
        "leader",
        **payload,
        reason="pr_created",
        stopped_session="s-windows",
    )
    events[-1]["idempotency_key"] = "lease.released:two"
    files["events/manifest.json"] = {
        "schema_version": "2.0",
        "storage_format": "partitioned-json",
        "project_id": PROJECT,
        "partitions": ["segment"],
        "active_partition_id": "segment",
        "next_partition_sequence": 2,
        "legacy_event_count": 0,
        "partition_size_limit_bytes": 256000,
    }
    files["events/partitions/segment.json"] = {
        "schema_version": "2.0",
        "project_id": PROJECT,
        "first_revision": 1,
        "partition_id": "segment",
        "state": "open",
        "events": events,
    }
    summary = {
        "status": "match",
        "reason": "checkpoint_chain_verified",
        "pr_state": "open",
        "head_sha": HEAD_SHA,
        "checkpoint_sha": CHECKPOINT_SHA,
    }

    def report():
        def read(path):
            key = path.removeprefix(".madk/")
            if key not in files:
                raise FileNotFoundError
            return json.dumps(files[key])

        return audit(read, summary, "a" * 40)

    return files, events, summary, report


def test_complete_deterministic_and_redacted(chain):
    _, _, _, report = chain
    original = report()
    assert original == report()
    assert all(row["status"] == "confirmed" for row in original["checks"].values())
    assert "private" not in json.dumps(original)
    assert "current_session_state" in original["manual_verification"]


@pytest.mark.parametrize(
    ("fault", "step", "expected"),
    [
        ("public_only", "lease_release_record", "unknown"),
        ("no_release", "lease_release_record", "missing"),
        ("no_delivery_event", "delivery_event", "missing"),
        ("wrong_project", "manifest_history", "conflict"),
        ("wrong_head", "public_pr", "conflict"),
        ("no_partition", "manifest_history", "missing"),
        ("replay", "manifest_history", "conflict"),
        ("wrong_actor", "lease_release_record", "conflict"),
        ("wrong_hash", "delivery_event", "conflict"),
    ],
)
def test_conservative_findings(chain, fault, step, expected):
    files, events, summary, report = chain
    if fault == "public_only":
        files.clear()
    elif fault == "no_release":
        events.pop()
    elif fault == "no_delivery_event":
        del events[-2:]
    elif fault == "wrong_project":
        files["events/manifest.json"]["project_id"] = "other"
    elif fault == "wrong_head":
        summary["head_sha"] = "b" * 40
    elif fault == "no_partition":
        del files["events/partitions/segment.json"]
    elif fault == "replay":
        events.append(dict(events[-1], expected_revision=len(events)))
    elif fault == "wrong_actor":
        events[-1]["actor_id"] = "windows"
    elif fault == "wrong_hash":
        files["deliveries/two.json"]["completed"] = ["changed"]
    result = report()
    assert result["checks"][step]["status"] == expected
    assert result["checks"]["lease_release_record"]["status"] != "confirmed"


def test_cli_verifies_committed_files_and_reports_schema(chain, tmp_path, capsys):
    from jsonschema import Draft202012Validator

    from madk_core.lifecycle_audit.__main__ import git, main

    files, _, evidence, _ = chain
    project = tmp_path / "project"
    project.mkdir()
    git(project, "init", "--template=")
    for name, data in files.items():
        path = project / ".madk" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
    git(project, "add", ".")
    git(
        project,
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.test",
        "commit",
        "-m",
        "Synthetic observations",
    )
    (project / ".madk/events/manifest.json").unlink()
    summary = tmp_path / "summary.json"
    summary.write_text(json.dumps(evidence), encoding="utf-8")
    assert main(["--project", str(project), "--pr-summary", str(summary)]) == 0
    result = json.loads(capsys.readouterr().out)
    schema = json.loads((REPO / "schemas/lifecycle-audit/report.schema.json").read_text())
    Draft202012Validator(schema).validate(result)
    assert result["observed_commit"] == git(project, "rev-parse", "HEAD").strip()
