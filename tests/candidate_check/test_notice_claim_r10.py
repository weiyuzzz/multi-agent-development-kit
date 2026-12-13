import json
from pathlib import Path

import pytest

from madk_core.assignment_inbox import LEADER_ID
from madk_core.assignment_inbox.team import inspect_team
from madk_core.candidate_check import REPO, check
from madk_core.candidate_check.__main__ import main
from madk_core.intake_audit.__main__ import git

EXAMPLES = Path(__file__).resolve().parents[2] / "examples/project/.madk"
ACCOUNT = "JohnBrown-31243"
STAMP = "2026-12-13T00:00:00Z"
UPDATED = "2026-12-13T00:00:01Z"
COMMENT = 123
TASK = "MADK-52-R10"
ISSUE = f"{REPO}#52"
REVISION = "a" * 40
ASSIGNMENT = "test-assignment"
PROJECT = "example-renovation-platform"
WORKER = "worker"
COMMIT = ("-c", "user.name=Fixture", "-c", "user.email=fixture@example.test", "commit")


@pytest.fixture
def notify(tmp_path):
    def read(*_, **__):
        return [
            {
                "id": COMMENT,
                "user": {"id": LEADER_ID, "login": "weiyuzzz"},
                "updated_at": STAMP,
                "body": f"### Leader 派单 · {TASK} · 首项执行 · 5 点\n指定 Mac @{ACCOUNT}，Refs #52。",
            }
        ], None

    return inspect_team(tmp_path / "inbox", account=ACCOUNT, issue=52, live=True, reader=read)


def mapping(**overrides):
    return {
        "schema_version": "1.0",
        "account": ACCOUNT,
        "comment_id": COMMENT,
        "updated_at": STAMP,
        "task_id": TASK,
        "issue_ref": ISSUE,
        "project_id": PROJECT,
        "worker_agent_id": WORKER,
        "assignment_id": ASSIGNMENT,
        "revision": REVISION,
    } | overrides


@pytest.fixture
def checkout(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    git(root, "init", "--template=")
    meta = root / ".madk"
    meta.mkdir()
    config = (EXAMPLES / "project.yml").read_text(encoding="utf-8")
    (meta / "project.yml").write_text(
        config.replace("example-org/renovation-backend", REPO), encoding="utf-8"
    )
    packet = json.loads(
        (EXAMPLES / "assignments/assignment-packet.example.json").read_text(encoding="utf-8")
    )

    def write(name, data):
        path = meta / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")

    def commit():
        git(root, "add", ".")
        git(root, *COMMIT, "--allow-empty", "-m", "fixture")
        return git(root, "rev-parse", "HEAD").strip()

    def snapshot(*, issue_ref=ISSUE, worker=WORKER, stage="active", missing=False, conflict=False):
        packet.update(
            assignment_id=ASSIGNMENT,
            issue_ref=issue_ref,
            preferred_worker_agent_id=worker,
            assignment_type=stage,
        )
        write(f"assignments/{ASSIGNMENT}.json", packet)
        event = {
            "schema_version": "1.0",
            "event_id": "event-1",
            "project_id": PROJECT,
            "event_type": "assignment.created",
            "aggregate_type": "assignment",
            "aggregate_id": ASSIGNMENT,
            "actor_id": "codex-leader",
            "expected_revision": 0,
            "idempotency_key": "creation-1",
            "payload": {
                key: packet[key]
                for key in ("issue_ref", "branch", "assignment_type", "preferred_worker_agent_id")
            },
        }
        if conflict:
            event["payload"]["branch"] = "other"
        write(
            "events/manifest.json",
            {
                "schema_version": "2.0",
                "storage_format": "partitioned-json",
                "project_id": PROJECT,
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
                    "project_id": PROJECT,
                    "partition_id": "segment",
                    "first_revision": 1,
                    "state": "open",
                    "events": [event],
                },
            )
        return commit()

    return root, snapshot, commit


def assert_result(result, status, code):
    assert result["status"] == status and result["reason_code"] == code
    assert result["schema_version"] == "1.0"
    assert result["reason"] and result["blockers"]
    assert result["execution_authorized"] is False


def test_missing_mapping_never_opens_checkout_and_hides_sensitive_values(
    notify, tmp_path, monkeypatch
):
    def reject(*_):
        pytest.fail("local project should not be opened")

    monkeypatch.setattr("madk_core.candidate_check.evaluate", reject)
    assert_result(
        check(notify, ACCOUNT, COMMENT, project=tmp_path / "private-project", revision=REVISION),
        "manual_check",
        "mapping_missing",
    )


@pytest.mark.parametrize(
    ("source_change", "expected", "reason"),
    [
        ({"schema_version": "1.0"}, "unknown", "legacy_notification"),
        ({"account": "weiyuzzz"}, "blocked", "wrong_account"),
        ({"candidates": []}, "unknown", "notification_missing"),
        ({"issue": 27}, "unknown", "notification_invalid"),
        ({"status": "unknown", "error_code": "incomplete_page"}, "unknown", "notification_unknown"),
    ],
)
def test_refuses_unsupported_missing_conflicting_sources(notify, source_change, expected, reason):
    assert_result(check(notify | source_change, ACCOUNT, COMMENT), expected, reason)


@pytest.mark.parametrize(
    ("override", "expected", "reason"),
    [
        ({"account": "weiyuzzz"}, "blocked", "mapping_conflict"),
        ({"task_id": "MADK-52-R1"}, "blocked", "mapping_conflict"),
        ({"issue_ref": f"{REPO}#27"}, "blocked", "mapping_conflict"),
        ({"updated_at": UPDATED}, "unknown", "notification_version_conflict"),
        ({"worker_agent_id": "../secrets"}, "unknown", "mapping_invalid"),
        ({"revision": "b" * 40}, "unknown", "revision_conflict"),
    ],
)
def test_operator_mapping_must_bind_exact_identity_and_version(
    notify, tmp_path, override, expected, reason
):
    assert_result(
        check(
            notify,
            ACCOUNT,
            COMMENT,
            mapping=mapping(**override),
            project=tmp_path,
            revision=REVISION,
        ),
        expected,
        reason,
    )


@pytest.mark.parametrize(
    ("changed", "code"),
    [
        ({"change": "withdrawn", "updated_at": UPDATED}, "notification_withdrawn"),
        ({"stage": "reserved"}, "notification_reserved"),
    ],
)
def test_revoked_or_reserved_notifications_cannot_reach_audit(notify, changed, code):
    notify["candidates"][0].update(changed)
    assert_result(check(notify, ACCOUNT, COMMENT, mapping=mapping()), "blocked", code)


@pytest.mark.parametrize(
    ("fixture_changes", "mapping_changes", "expected", "reason"),
    [
        ({}, {}, "needs_live_check", "local_checks_matched"),
        ({"worker": "someone-else"}, {}, "blocked", "wrong_worker"),
        ({"issue_ref": f"{REPO}#27"}, {}, "blocked", "assignment_scope_conflict"),
        ({}, {"project_id": "another-project"}, "blocked", "assignment_scope_conflict"),
        ({}, {"assignment_id": "missing-packet"}, "unknown", "missing_committed_evidence"),
        ({"stage": "reserved"}, {}, "blocked", "reserved_or_rework"),
        ({"missing": True}, {}, "unknown", "missing_committed_evidence"),
        ({"conflict": True}, {}, "unknown", "event_conflict"),
    ],
)
def test_real_local_git_chain_matches_notification_and_pinned_packet(
    notify,
    checkout,
    fixture_changes,
    mapping_changes,
    expected,
    reason,
):
    root, snapshot, _ = checkout
    revision = snapshot(**fixture_changes)
    before = git(root, "status", "--porcelain")
    result = check(
        notify,
        ACCOUNT,
        COMMENT,
        mapping=mapping(revision=revision, **mapping_changes),
        project=root,
        revision=revision,
    )
    assert_result(result, expected, reason)
    assert git(root, "status", "--porcelain") == before
    assert git(root, "rev-parse", "HEAD").strip() == revision
    serialized = json.dumps(result)
    assert (
        str(root) not in serialized and ASSIGNMENT not in serialized and PROJECT not in serialized
    )


def test_moved_head_is_unknown(notify, checkout):
    root, snapshot, commit = checkout
    rev = snapshot()
    commit()
    assert_result(
        check(notify, ACCOUNT, COMMENT, mapping=mapping(revision=rev), project=root, revision=rev),
        "unknown",
        "stale_revision",
    )


def test_cli_outputs_versioned_chinese_without_file_details(notify, tmp_path, capsys):
    file = tmp_path / "notice.json"
    file.write_text(json.dumps(notify), encoding="utf-8")
    args = ["--notification", str(file), "--account", ACCOUNT, "--comment-id", str(COMMENT)]
    assert main(args) == 4
    assert_result(json.loads(capsys.readouterr().out), "manual_check", "mapping_missing")
    file.write_text('{"private-duplicate":1,"private-duplicate":2}', encoding="utf-8")
    assert main(args) == 2
    output = capsys.readouterr().out
    assert "private-duplicate" not in output and str(file) not in output
    assert_result(json.loads(output), "unknown", "invalid_input")
