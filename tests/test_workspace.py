import json
import subprocess
from pathlib import Path

import jsonschema
import pytest
from test_github_adapter import assignment_packet

from madk_core import workspace
from madk_core.cli import main
from madk_core.errors import PolicyViolation


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "user"))


def git(root, *args):
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=test@example.invalid",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        cwd=root,
        check=True,
        capture_output=True,
    )


def test_origin(monkeypatch):
    for url in ("git@github.com:acme/business.git", "https://github.com/ACME/business"):
        monkeypatch.setattr(workspace, "_git", lambda *_, url=url: url)
        workspace._check_origin(".", "acme/business")
        with pytest.raises(PolicyViolation):
            workspace._check_origin(".", "other/business")


def test_two_clones(tmp_path, monkeypatch, capsys):
    remote = tmp_path / "origin.git"
    a, b = tmp_path / "first worker", tmp_path / "second worker"
    packet = assignment_packet()
    branch = packet["branch"]
    git(tmp_path, "init", "--bare", str(remote))
    git(tmp_path, "init", "-b", branch, str(a))
    git(a, "remote", "add", "origin", str(remote))
    git(a, "commit", "--allow-empty", "-m", "initial")
    git(a, "push", "origin", "HEAD")
    path = tmp_path / "packet.json"
    path.write_text(json.dumps(packet))
    report = tmp_path / "handoff.json"
    checkpoint = [
        "checkpoint",
        "--next-step", "Run regression",
        "--known-pitfall", "Fresh checkout",
        "--passed", "ac-1",
        "--workspace",
        str(a),
        "--packet",
        str(path),
        "--session-id",
        "worker-a",
        "--output",
        str(report),
        "--completed",
        "第一步",
        "--remaining",
        "继续测试",
        "--test",
        "pytest",
        "passed",
    ]
    assert main(checkpoint) == 2  # local fixture is not the assigned GitHub URL
    monkeypatch.setattr(workspace, "_check_origin", lambda *_: None)
    (a / "file").write_text("work")
    assert main(checkpoint) == 2
    git(a, "add", "file")
    git(a, "commit", "-m", "work")
    assert main(checkpoint) == 2
    assert not report.exists()
    git(a, "push", "origin", "HEAD")
    assert main(checkpoint) == 0
    original = report.read_bytes()
    doc = json.loads(original)
    assert doc["next_steps"] == ["Run regression"]
    assert doc["known_pitfalls"] == ["Fresh checkout"]
    assert doc["acceptance_checklist"][0]["passes"] is True
    schema = Path(__file__).resolve().parents[1] / "schemas/handoff-report.schema.json"
    jsonschema.validate(json.loads(original), json.loads(schema.read_text()))
    assert main(checkpoint) == 2 and report.read_bytes() == original
    git(tmp_path, "clone", "-b", branch, str(remote), str(b))
    resume = [
        "resume",
        "--workspace",
        str(b),
        "--packet",
        str(path),
        "--report",
        str(report),
        "--previous-stopped",
    ]
    assert main(resume) == 2
    packet.update(assignment_id="asg_next", preferred_worker_agent_id="worker-b")
    path.write_text(json.dumps(packet))
    capsys.readouterr()
    assert main(resume) == 0
    assert json.loads(capsys.readouterr().out)["remaining"] == ["继续测试"]
    git(b, "switch", "-c", "unrelated")
    assert main(resume) == 2
    git(b, "switch", branch)
    git(a, "commit", "--allow-empty", "-m", "late update")
    git(a, "push", "origin", "HEAD")
    assert main(resume) == 2
    git(b, "pull", "--ff-only", "origin", branch)
    assert main(resume) == 2
    assert "stale" in capsys.readouterr().err


def test_remember_before_push_from_other_clone(tmp_path, monkeypatch, capsys):
    packet = assignment_packet()
    branch = packet["branch"]
    path = tmp_path / "packet.json"
    path.write_text(json.dumps(packet))
    a = tmp_path / "first clone"
    b = tmp_path / "独立 clone"
    git(tmp_path, "init", "-b", branch, str(a))
    git(a, "commit", "--allow-empty", "-m", "base")
    git(tmp_path, "clone", str(a), str(b))
    git(b, "commit", "--allow-empty", "-m", "ahead")
    head = workspace._git(b, "rev-parse", "HEAD")
    git(b, "remote", "set-url", "origin", "https://github.com/acme/business.git")
    git(a, "remote", "add", "origin", "https://github.com/acme/business.git")
    sub = b / "nested"
    sub.mkdir()
    monkeypatch.chdir(sub)
    cmd = ["workspace", "--packet", str(path)]
    assert main(cmd + ["--remember", "--expect-commit", head]) == 0
    capsys.readouterr()
    monkeypatch.chdir(a)
    assert main(cmd + ["--expect-commit", head]) == 0
    assert Path(capsys.readouterr().out.strip()) == b.resolve()
    assert main(cmd + ["--workspace", str(a), "--expect-commit", head]) == 2
    assert "Expected commit" in capsys.readouterr().err
    git(b, "switch", "-c", "wrong")
    assert main(cmd) == 2
    git(b, "switch", branch)
    git(b, "remote", "set-url", "origin", "https://github.com/wrong/business.git")
    assert main(cmd) == 2
    b.rename(tmp_path / "moved")
    assert main(cmd) == 2
    assert "missing" in capsys.readouterr().err
    assert main(cmd + ["--remember"]) == 0
    assert Path(capsys.readouterr().out.strip()) == a.resolve()


def test_linked_worktree_and_reuse(tmp_path, monkeypatch, capsys):
    packet = assignment_packet()
    packet_file = tmp_path / "packet.json"
    packet_file.write_text(json.dumps(packet))
    base, linked, remote = tmp_path / "base", tmp_path / "linked tree", tmp_path / "remote.git"
    git(tmp_path, "init", "--bare", str(remote))
    git(tmp_path, "init", "-b", "main", str(base))
    git(base, "commit", "--allow-empty", "-m", "base")
    git(base, "remote", "add", "origin", str(remote))
    git(base, "worktree", "add", "-b", packet["branch"], str(linked))
    git(linked, "push", "origin", "HEAD")
    monkeypatch.setattr(workspace, "_check_origin", lambda *_: None)
    report = tmp_path / "report.json"
    cmd = ["--packet", str(packet_file)]
    monkeypatch.chdir(linked)
    assert (
        main(
            [
                "checkpoint",
                *cmd,
                "--session-id",
                "session-a",
                "--remaining",
                "tests",
                "--output",
                str(report),
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert str(linked) not in report.read_text()
    monkeypatch.chdir(base)
    assert main(["workspace", *cmd]) == 0
    assert Path(capsys.readouterr().out.strip()) == linked.resolve()
    packet["assignment_id"] = "replacement"
    packet_file.write_text(json.dumps(packet))
    assert main(["workspace", *cmd]) == 2
    assert (
        main(
            [
                "resume",
                *cmd,
                "--workspace",
                str(linked),
                "--report",
                str(report),
                "--previous-stopped",
            ]
        )
        == 0
    )
    assert main(["resume", *cmd, "--report", str(report), "--previous-stopped"]) == 0


def test_workspace_uses_declared_delivery_origin(tmp_path):
    packet = assignment_packet() | {"delivery_repository": "acme/project-madk"}
    path = tmp_path / "packet.json"
    path.write_text(json.dumps(packet))
    git(tmp_path, "init", "-b", packet["branch"])
    git(tmp_path, "commit", "--allow-empty", "-m", "base")
    git(tmp_path, "remote", "add", "origin", "https://github.com/acme/business.git")
    args = ["workspace", "--packet", str(path), "--workspace", str(tmp_path)]
    assert main(args) == 2
    git(tmp_path, "remote", "set-url", "origin", "https://github.com/acme/project-madk.git")
    assert main(args) == 0
