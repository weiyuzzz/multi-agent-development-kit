import json
import subprocess
from pathlib import Path

import jsonschema
import pytest
from test_github_adapter import assignment_packet

from madk_core import workspace
from madk_core.cli import main
from madk_core.errors import PolicyViolation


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
