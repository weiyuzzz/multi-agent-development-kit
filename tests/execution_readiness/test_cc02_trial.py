import json
import subprocess
from pathlib import Path

import pytest

from madk_core.execution_readiness import trial

AUDIT = Path(__file__).resolve().parents[2] / "docs/host-session/execution-example.json"


@pytest.fixture
def setup(tmp_path, monkeypatch):
    repo = tmp_path / "private-repo"
    repo.mkdir()

    def git(*args):
        return subprocess.check_output(
            [
                "git",
                "-C",
                str(repo),
                "-c",
                "user.name=Demo",
                "-c",
                "user.email=demo@example.invalid",
                "-c",
                "commit.gpgSign=false",
                *args,
            ],
            encoding="utf-8",
        ).strip()

    git("init", "-q")
    git("commit", "--allow-empty", "-m", "blank")
    head = git("rev-parse", "HEAD")
    monkeypatch.setattr(
        trial,
        "report",
        lambda **kw: {
            "repository": "clean_blank",
            "codex": "help_present",
            "execution_authorized": False,
        },
    )
    receipt = tmp_path / "private.jsonl"
    rows = [
        {"type": "thread.started", "thread_id": "demo-53"},
        {"type": "turn.started"},
        {"type": "item.completed", "item": {"type": "agent_message", "text": "MADK-R3-OK"}},
        {"type": "turn.completed"},
    ]
    receipt.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    return (tmp_path / "plans", repo, 1), head, receipt, git


def test_unapproved_duplicate(setup):
    args, head, receipt, _ = setup
    result = trial.plan(*args, head, 1000)
    assert not result["execution_authorized"]
    path = args[0] / "trial-1.json"
    original = path.read_bytes()
    assert b"private" not in original
    assert trial.plan(*args, head, 1000, True)["reason"] == "重复编号"
    assert trial.check(*args, receipt, "demo-53", AUDIT)["reason"] == "未批准"
    assert original == path.read_bytes()
    with pytest.raises(ValueError):
        trial.plan(args[1] / "plans", args[1], 2, head, 1000)


@pytest.mark.parametrize("limit,expected", [(950, "timeout"), (1000, "synthetic_evidence_only")])
def test_structural_only(setup, limit, expected, monkeypatch):
    args, head, receipt, _ = setup
    trial.plan(*args, head, limit, True)
    monkeypatch.setattr(trial, "report", lambda **kw: pytest.fail("check must not probe"))
    before = receipt.read_bytes(), receipt.stat().st_mtime_ns
    result = trial.check(*args, receipt, "demo-53", AUDIT)
    assert result["audit"] == expected and result["receipt"] == "fields_match_only"
    assert not any(result[k] for k in ("execution_authorized", "real_execution_verified", "retry"))
    assert "demo-53" not in str(result)
    assert result == trial.check(*args, receipt, "demo-53", AUDIT)
    assert before == (receipt.read_bytes(), receipt.stat().st_mtime_ns)


def test_missing_and_ambiguous(setup):
    args, head, receipt, _ = setup
    trial.plan(*args, head, 1000, True)
    assert trial.check(*args, receipt, "demo-53")["reason"] == "缺审计"
    assert trial.check(*args, receipt, "other")["receipt"] == "identity_mismatch"
    receipt.write_text('{"type":"secret","type":"duplicate"}', encoding="utf-8")
    assert trial.check(*args, receipt, "demo-53")["receipt"] == "unknown"
    receipt.unlink()
    assert trial.check(*args, receipt, "demo-53")["receipt"] == "unknown"


def test_changed_tree_and_commit(setup):
    args, head, receipt, git = setup
    trial.plan(*args, head, 1000, True)
    changed = args[1] / "changed"
    changed.touch()
    assert trial.check(*args, receipt, "demo-53", AUDIT)["after"] == "dirty"
    changed.unlink()
    git("commit", "--allow-empty", "-m", "drift")
    assert trial.check(*args, receipt, "demo-53", AUDIT)["after"] == "drift"


def test_precheck_timeout(setup, monkeypatch):
    args, head, _, _ = setup
    monkeypatch.setattr(
        trial, "report", lambda **kw: {"repository": "clean_blank", "codex": "timeout"}
    )
    assert trial.plan(*args, head, 1000)["reason"] == "预检未核实"
    assert not args[0].exists()
