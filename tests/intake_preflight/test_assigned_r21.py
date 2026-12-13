import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from madk_core.assignment_inbox import LEADER_ID
from madk_core.candidate_check import REPO
from madk_core.intake_audit.__main__ import git
from madk_core.intake_preflight import assigned

EXAMPLES = Path(__file__).resolve().parents[2] / "examples/project/.madk"
ACCOUNT = "JohnBrown-31243"
COMMENT = 123
TASK = "MADK-52-R10"
ISSUE = f"{REPO}#52"
ASSIGNMENT = "test-assignment"
PROJECT = "example-renovation-platform"
WORKER = "worker"
COMMIT = ("-c", "user.name=Fixture", "-c", "user.email=fixture@example.test", "commit")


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
            branch="feature/52-example",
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


@pytest.fixture
def case(tmp_path, checkout, monkeypatch):
    project, snapshot, _ = checkout
    revision = snapshot()
    source = tmp_path / "source"
    source.mkdir()
    git(source, "init", "--template=", "-b", "main")
    git(source, "remote", "add", "origin", f"https://github.com/{REPO}.git")
    (source / "sample").write_text("data")
    git(source, "add", ".")
    git(source, *COMMIT, "-m", "base")
    baseline = git(source, "rev-parse", "HEAD").strip()
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    mapping = {
        "schema_version": "2.0",
        "worker_id": "mac",
        "account": ACCOUNT,
        "comment_id": COMMENT,
        "updated_at": stamp,
        "task_id": TASK,
        "issue_ref": ISSUE,
        "project_id": PROJECT,
        "worker_agent_id": WORKER,
        "assignment_id": ASSIGNMENT,
        "revision": revision,
    }
    path = tmp_path / "mapping.json"
    path.write_text(json.dumps(mapping))
    rows = [
        {
            "id": COMMENT,
            "user": {"id": LEADER_ID, "login": "weiyuzzz"},
            "updated_at": stamp,
            "body": f"### Leader 派单 · {TASK} · 首项执行 · 5 点\n指定 Mac @{ACCOUNT}，Refs #52。本轮 main 固定基线 `{baseline}`，分支 `feature/52-example`。",
        }
    ]

    def page(*_):
        return rows, None

    monkeypatch.setattr(assigned, "_page", page)
    monkeypatch.setattr("madk_core.worker_brief._page", page)
    target = tmp_path / "destination"
    args = [
        "--account",
        ACCOUNT,
        "--worker-id",
        "mac",
        "--worker",
        WORKER,
        "--issue",
        "52",
        "--comment-id",
        str(COMMENT),
        "--source",
        str(source),
        "--destination",
        str(target),
        "--branch",
        "feature/52-example",
        "--baseline",
        baseline,
        "--cache-dir",
        str(tmp_path / "cache"),
        "--project",
        str(project),
        "--revision",
        revision,
        "--mapping",
        str(path),
        "--live",
    ]
    return args, source, target, rows


def test_confirm_and_preserve(case):
    args, source, target, _ = case
    assert assigned.main(args) == 1
    assert not target.exists()
    args.append("--confirm-verified")
    assert assigned.main(args) == 0
    assert git(target / "repo", "branch", "--show-current").strip() == "feature/52-example"
    assert git(target / "repo", "rev-parse", "HEAD") == git(source, "rev-parse", "main")
    dirty = target / "repo" / "unpublished"
    dirty.write_text("keep")
    assert assigned.main(args) == 1
    assert dirty.read_text() == "keep"
    other = target.with_name("other")
    assert assigned.main(args + ["--destination", str(other)]) == 1
    assert not other.exists()


@pytest.mark.parametrize(
    "fault",
    ["drift", "reserved", "receipt", "branch", "version", "mapping", "wrong_worker", "existing"],
)
def test_diagnostic_only(case, fault):
    args, source, target, rows = case
    if fault == "drift":
        git(source, *COMMIT, "--allow-empty", "-m", "move")
    elif fault == "reserved":
        rows[0]["body"] = rows[0]["body"].replace("首项执行", "Reserved 预留")
    elif fault == "receipt":
        rows.append(dict(rows[0], id=999, body=f"ACCEPTED · {TASK}"))
    elif fault == "branch":
        rows[0]["body"] = rows[0]["body"].replace("52-example", "52-other")
    elif fault == "version":
        rows[0]["updated_at"] = "2020-01-01T00:00:00Z"
    elif fault == "mapping":
        args.extend(["--mapping", str(source / "missing")])
    elif fault == "wrong_worker":
        args.extend(["--worker", "someone"])
    else:
        target.mkdir()
        (target / "local").write_text("preserve")
    assert assigned.main(args + ["--confirm-verified"]) == 1
    if fault == "existing":
        assert (target / "local").read_text() == "preserve"
    else:
        assert not target.exists()


def test_interrupt(case, monkeypatch):
    args, _, target, _ = case

    def interrupt(*_):
        raise KeyboardInterrupt

    monkeypatch.setattr(assigned, "clone", interrupt)
    args.append("--confirm-verified")
    assert assigned.main(args) == 130
    assert target.is_dir()
    assert assigned.main(args) == 1


@pytest.mark.parametrize(
    "fault",
    [
        "success",
        "ambiguous",
        "reserved",
        "withdrawn",
        "network",
        "interrupt",
        "decline",
        "receipt",
        "edited",
        "offline",
    ],
)
def test_guided_r22(case, monkeypatch, fault, capsys):
    from madk_core.inbox_watch import intake
    from madk_core.intake_preflight import guided

    args, _source, target, rows = case
    index = args.index("--comment-id")
    del args[index : index + 2]
    if fault == "offline":
        args.remove("--live")
    if fault == "reserved":
        rows[0]["body"] = rows[0]["body"].replace("首项执行", "Reserved 预留")
    if fault == "ambiguous":
        rows.append(dict(rows[0], id=456, body=rows[0]["body"].replace(TASK, "MADK-52-R11")))

    def fetch(*params):
        if fault == "network":
            raise OSError
        return rows, None

    monkeypatch.setattr(intake, "_page", fetch)
    prompts = []

    def confirm(prompt):
        prompts.append(prompt)
        if fault == "interrupt":
            raise KeyboardInterrupt
        if fault == "withdrawn":
            rows.clear()
        if fault == "receipt":
            rows.append(dict(rows[0], id=999, body=f"ACCEPTED · {TASK}"))
        if fault == "edited":
            rows[0]["updated_at"] = "2020-01-01T00:00:00Z"
        return "no" if fault == "decline" else f"确认 {TASK} {COMMENT}"

    monkeypatch.setattr("builtins.input", confirm)
    code = guided.main(args)
    if fault == "success":
        assert code == 0
        assert (target / "repo" / "sample").read_text() == "data"
        assert str(target.resolve() / "repo") in capsys.readouterr().out
        assert guided.main(args) == 1
        assert len(prompts) == 1
    else:
        assert code == (130 if fault == "interrupt" else 1)
        assert not target.exists()
        if fault in ("ambiguous", "reserved", "network", "offline"):
            assert not prompts
