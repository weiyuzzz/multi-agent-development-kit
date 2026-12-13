import json
import os
import subprocess
import sys
from pathlib import Path

import jsonschema
import pytest

from madk_core import execution_readiness as check

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((ROOT / "schemas/execution-readiness/report-v1.json").read_text("utf-8"))


def git(path, *args):
    return subprocess.check_output(
        ["git", "-C", str(path), "-c", "user.name=Demo", "-c", "user.email=demo@example.invalid",
         "-c", "commit.gpgSign=false", *args],
        encoding="utf-8",
    ).strip()


@pytest.fixture
def blank(tmp_path):
    repo = tmp_path / "private-repo"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "commit", "--allow-empty", "-m", "blank")
    return repo, git(repo, "rev-parse", "HEAD")


def test_offline(monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("external call"))
    data = check.report()
    jsonschema.validate(data, SCHEMA)
    assert data["codex"] == data["repository"] == "offline"


def test_repo(blank):
    repo, head = blank
    index = repo / ".git" / "index"
    before = index.read_bytes(), index.stat().st_mtime_ns
    assert check.repository(repo, head) == "clean_blank"
    assert before == (index.read_bytes(), index.stat().st_mtime_ns)
    assert check.repository(repo.parent, head) == "no_repository"
    assert check.repository(repo, head[:7]) == "invalid_head"
    git(repo, "commit", "--allow-empty", "-m", "second")
    assert check.repository(repo, head) == "drift"
    current = git(repo, "rev-parse", "HEAD")
    file = repo / "secret"
    file.write_bytes(b"private")
    assert check.repository(repo, current) == "dirty"
    git(repo, "add", "secret")
    file.unlink()
    assert check.repository(repo, current) == "dirty"
    git(repo, "commit", "-m", "nonempty")
    assert check.repository(repo, git(repo, "rev-parse", "HEAD")) == "not_blank"


@pytest.mark.parametrize("outcome", ["missing", "timeout", "unknown", "incomplete"])
def test_tool(monkeypatch, blank, outcome):
    def fake(args):
        if outcome == "missing":
            raise FileNotFoundError("secret")
        if outcome == "timeout":
            raise subprocess.TimeoutExpired("secret", 1)
        if outcome == "incomplete" and args == ("--version",):
            return "codex-cli " + check.capabilities.VERSION
        return "secret"

    monkeypatch.setattr(check.capabilities, "_read", fake)
    data = check.report(local=True, root=blank[0], expected=blank[1])
    jsonschema.validate(data, SCHEMA)
    assert data["codex"] == outcome and data["repository"] == "clean_blank"
    assert "secret" not in str(data) and "private-repo" not in str(data)


def test_allowlist(monkeypatch, blank):
    calls = []

    def fake(args):
        calls.append(args)
        if args == ("--version",):
            return "codex-cli " + check.capabilities.VERSION
        return "Usage: codex exec [OPTIONS] [PROMPT]"

    monkeypatch.setattr(check.capabilities, "_read", fake)
    data = check.report(local=True, root=blank[0], expected=blank[1])
    assert data["codex"] == "help_present" and not data["execution_authorized"]
    assert calls == [("--version",), ("exec", "--help"), ("exec", "resume", "--help"),
                     ("queue", "--help"), ("cloud", "exec", "--help"), ("cloud", "status", "--help")]


def test_cli_redaction(tmp_path):
    for flags in ([], ["--json"]):
        result = subprocess.run(
            [sys.executable, "-m", "madk_core.execution_readiness", "--local", "--repo",
             str(tmp_path / "private-path"), "--head", "0" * 40, *flags],
            env=dict(os.environ, PATH="", PYTHONPATH=str(ROOT / "src"), PYTHONIOENCODING="cp1252"),
            capture_output=True, encoding="utf-8", check=True,
        )
        assert "private-path" not in result.stdout + result.stderr
        assert "费用上限" in result.stdout
        if flags:
            jsonschema.validate(json.loads(result.stdout), SCHEMA)
