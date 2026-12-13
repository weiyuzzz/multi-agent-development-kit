import json
from pathlib import Path

import pytest

from madk_core import worker_precheck
from madk_core.assignment_inbox import LEADER_ID
from madk_core.assignment_inbox.team import inspect_team
from madk_core.candidate_check import REPO
from madk_core.intake_audit.__main__ import git
from madk_core.worker_precheck.__main__ import main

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


def args(tmp_path, account=ACCOUNT):
    return [
        "--account",
        account,
        "--issue",
        "52",
        "--comment-id",
        str(COMMENT),
        "--cache-dir",
        str(tmp_path / "inbox"),
    ]


@pytest.mark.parametrize(
    "fault,expected",
    [({}, 3), ({"missing": True}, 2), ({"conflict": True}, 2), ({"worker": "other"}, 1)],
)
def test_single_command_git_evidence(tmp_path, notify, checkout, capsys, fault, expected):
    root, snapshot, _ = checkout
    rev = snapshot(**fault)
    path = tmp_path / "mapping.json"
    path.write_text(json.dumps(mapping(revision=rev)), encoding="utf-8")
    before = git(root, "status", "--porcelain")
    assert (
        main(
            args(tmp_path)
            + ["--mapping", str(path), "--project", str(root), "--revision", rev, "--json"]
        )
        == expected
    )
    output = json.loads(capsys.readouterr().out)
    assert output["execution_authorized"] is False
    assert "可能过期" in output["checklist"][0]
    assert str(root) not in json.dumps(output)
    assert before == git(root, "status", "--porcelain")


def test_offline_wrong_account_and_missing_mapping(tmp_path, notify, capsys):
    assert main(args(tmp_path, "weiyuzzz")) == 2
    assert "未找到唯一" in capsys.readouterr().out
    assert main(args(tmp_path)) == 4
    assert "待人工核实" in capsys.readouterr().out


def test_network_failure_does_not_promote_cache(tmp_path, notify, monkeypatch, capsys):
    def offline(*_args, **_kwargs):
        raise OSError

    monkeypatch.setattr("http.client.HTTPSConnection", offline)
    assert main(args(tmp_path) + ["--live"]) == 2
    assert "状态未知" in capsys.readouterr().out


@pytest.mark.parametrize(
    "change,stage,code",
    [("withdrawn", "candidate", 1), ("new", "reserved", 1), ("new", "candidate", 4)],
)
def test_live_and_repeat(tmp_path, notify, monkeypatch, change, stage, code):
    notify["candidates"][0].update(change=change, stage=stage)

    def read(*a, **kw):
        if kw.get("live"):
            return notify
        return inspect_team(*a, **kw)

    monkeypatch.setattr(worker_precheck, "inspect_team", read)
    assert main(args(tmp_path) + ["--live"]) == code
    if code == 4:
        notify["candidates"].clear()
        assert main(args(tmp_path) + ["--live"]) == 4
