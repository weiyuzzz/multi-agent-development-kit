from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pytest

from madk_core.cli import init_project, main
from madk_core.config import load_document, validate_project_config


class CliBootstrapTests(unittest.TestCase):
    def test_init_creates_valid_project_structure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            init_project(
                root,
                project_id="project-a",
                name="Project A",
                leader_agent_id="leader-a",
                repository="owner/repo",
            )
            config_path = root / ".madk" / "project.yml"
            if not config_path.exists():
                config_path = root / ".madk" / "project.json"
            data = load_document(config_path)
            self.assertEqual(validate_project_config(data), [])
            self.assertTrue((root / ".madk" / "events" / "events.jsonl").exists())
            self.assertTrue((root / ".madk" / "snapshots" / "current.json").exists())


@pytest.fixture
def business_repo(tmp_path):
    source = Path(__file__).parents[1] / "templates/business-repo"
    root = tmp_path / "sample project"
    shutil.copytree(source, root)
    (root / "docs/ARCHITECTURE.md").write_text("# Decisions")
    (root / "README.md").write_text("# Example")
    return root


def check(root, capsys):
    status = main(["check-repo", str(root)])
    output = capsys.readouterr()
    assert not output.err and len(output.out.splitlines()) == 1
    data = json.loads(output.out)
    assert data["ok"] is (not data["issues"])
    assert status == (0 if data["ok"] else 1)
    assert all(row["fix"] and row["path"] for row in data["issues"])
    return {(row["code"], row["path"]) for row in data["issues"]}


def test_toolkit_root_smoke(tmp_path, capsys):
    root = Path(__file__).resolve().parents[1]
    assert check(root, capsys) == set()
    result = subprocess.run(
        [sys.executable, str(root / "init")],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "MADK smoke passed" in result.stdout
    assert not list(tmp_path.iterdir())


def test_check_repo_is_read_only(business_repo, capsys):
    root = business_repo
    script = root / "init.sh"
    assert script.read_bytes().startswith(b"#!/bin/sh\n")
    script.write_bytes(b"#!/bin/sh\ntouch SHOULD_NOT_EXIST\n")

    def snapshot():
        return {p: p.read_bytes() if p.is_file() else None for p in root.rglob("*")}

    before = snapshot()
    assert not check(root, capsys)
    assert snapshot() == before
    assert not (root / ".madk").exists()


def test_report_all_missing_and_do_not_create(tmp_path, capsys):
    missing = tmp_path / "missing"
    assert check(missing, capsys) == {("invalid_root", ".")}
    assert not missing.exists()
    assert check(tmp_path, capsys) == {
        ("missing_file", "AGENTS.md"),
        ("missing_directory", "docs/exec-plans/active"),
        ("missing_directory", "docs/exec-plans/completed"),
        ("missing_file", "docs/exec-plans/tech-debt-tracker.md"),
        ("invalid_init", "init.sh"),
    }
    assert not list(tmp_path.iterdir())


def test_map_limits_and_references(business_repo, capsys):
    root = business_repo
    guide = root / "AGENTS.md"
    (root / "docs/a b.md").touch()
    text = (
        "[ok](./README.md#start) [url](https://example.org/a) [here](#top)\n"
        "[space](docs/a%20b.md) [space](<docs/a b.md>)\n"
        "[ref]: docs/ARCHITECTURE.md\n"
        "`python -m pytest tests/missing`\n"
        "```md\n[example](missing)\n```\n"
    )
    guide.write_text(text + "ok\n" * (100 - len(text.splitlines())), encoding="utf-8-sig")
    assert not check(root, capsys)
    with guide.open("a", encoding="utf-8") as out:
        out.write("[a](docs/gone.md) `docs/missing.md` [b](%2e%2e/outside)\n")
    assert check(root, capsys) == {
        ("long_map", "AGENTS.md"),
        ("invalid_reference", "docs/gone.md"),
        ("invalid_reference", "docs/missing.md"),
        ("invalid_reference", "../outside"),
    }


@pytest.mark.parametrize(("raw", "code"), [(b"\xff", "unreadable_map"), (b" ", "empty_map")])
def test_invalid_map(business_repo, capsys, raw, code):
    (business_repo / "AGENTS.md").write_bytes(raw)
    assert check(business_repo, capsys) == {(code, "AGENTS.md")}


def test_invalid_init(business_repo, capsys):
    script = business_repo / "init.sh"
    script.write_bytes(b"echo missing interpreter\n")
    assert check(business_repo, capsys) == {("invalid_init", "init.sh")}
    script.write_bytes(b"#!/bin/sh\r\nexit 0\r\n")
    assert check(business_repo, capsys) == {("invalid_init", "init.sh")}
    if os.name == "nt":
        (business_repo / "init.ps1").write_text("throw 'must not run'")
        assert not check(business_repo, capsys)
    else:
        script.write_bytes(b"#!/bin/sh\nexit 0\n")
        script.chmod(0o644)
        assert check(business_repo, capsys) == {("invalid_init", "init.sh")}


def test_no_link_escape(business_repo, capsys):
    root = business_repo
    try:
        (root / "outside").symlink_to(root.parent, target_is_directory=True)
    except OSError:
        pytest.skip("Creating symbolic links requires device permission")
    (root / "AGENTS.md").write_text("[external](outside/hidden.md)")
    (root.parent / "hidden.md").touch()
    assert check(root, capsys) == {("invalid_reference", "outside/hidden.md")}


if __name__ == "__main__":
    unittest.main()
