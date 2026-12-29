"""Install guide + `madk self-check`: docs and CLI must not drift apart."""

import argparse
import json
import re
import shlex
from pathlib import Path

import pytest

from madk_core.cli import build_parser, main
from madk_core.self_check import REQUIRED_GITHUB, REQUIRED_TOP_LEVEL, collect_checks

GUIDE = Path(__file__).resolve().parents[1] / "docs" / "INSTALL-GUIDE.md"


def _subcommands(parser):
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return action.choices
    return {}


def _guide_madk_commands():
    commands = []
    for line in GUIDE.read_text(encoding="utf-8").splitlines():
        match = re.match(r"\s*madk\s+([a-z][a-z-]*)(?:\s+([a-z][a-z-]*))?", line)
        if match:
            commands.append((match.group(1), match.group(2)))
    return commands


def test_guide_initializes_a_paused_enrollment_project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    guide = GUIDE.read_text(encoding="utf-8").replace("\\\n", " ")
    block = guide.split("## 2.", 1)[1].split("## 3.", 1)[0].split("```sh", 1)[1].split("```", 1)[0]
    commands = [shlex.split(line) for line in block.splitlines() if line.strip()]
    assert [cmd[:2] for cmd in commands] == [
        ["madk", "init"],
        ["madk", "validate-project"],
        ["madk", "validate-events"],
    ]
    for cmd in commands:
        assert main(cmd[1:]) == 0
    root = tmp_path / ".madk"
    assert {p.name for p in root.glob("agents.*")} == {"agents.json"}
    assert {p.name for p in root.glob("project.*")} == {"project.json"}
    config = json.loads((root / "project.json").read_text(encoding="utf-8"))
    assert config["policies"]["dispatch"] == {"version": "1.0", "paused": True, "outcomes": {}}
    assert json.loads((root / "agents.json").read_bytes())["agents"] == []
    assert json.loads((root / "snapshots/current.json").read_bytes())["assignments"] == []
    assert (root / "events/events.jsonl").read_bytes() == b""


@pytest.mark.parametrize("suffix", ["json", "yml", "yaml"])
def test_init_preserves_existing_state_and_never_adds_a_registry(tmp_path, suffix, capsys):
    root = tmp_path / ".madk"
    root.mkdir()
    (root / f"agents.{suffix}").write_bytes(b"existing registry")
    (root / f"project.{suffix}").write_bytes(b"existing project")
    before = {p.name: p.read_bytes() for p in root.iterdir()}
    cmd = [
        "init",
        str(tmp_path),
        "--project-id",
        "demo",
        "--name",
        "Demo",
        "--leader-agent-id",
        "leader",
        "--repository",
        "owner/repo",
    ]
    for flags in ([], ["--json"]):
        assert main(cmd + flags) == 2
        assert ".madk" in capsys.readouterr().err
        assert {p.name: p.read_bytes() for p in root.iterdir()} == before


def test_guide_arguments_parse_and_claim_has_private_state():
    parser = build_parser()
    guide = GUIDE.read_text(encoding="utf-8").replace("\\\n", " ")
    modes = []
    for command in re.findall(r"^madk .+$", guide, re.MULTILINE):
        args = parser.parse_args(shlex.split(command)[1:])
        if getattr(args, "github_command", None) == "auto-claim":
            modes.append(args.claim)
            if args.claim:
                assert args.state_dir
    assert modes == [False, True]


def test_every_guide_command_exists_in_cli():
    top = _subcommands(build_parser())
    github = _subcommands(top["github"])
    commands = _guide_madk_commands()
    assert commands, "guide must contain runnable madk commands"
    for first, second in commands:
        assert first in top, f"guide uses missing command: madk {first}"
        if first == "github":
            assert second in github, f"guide uses missing command: madk github {second}"


def test_guide_covers_full_flow_and_required_commands():
    text = GUIDE.read_text(encoding="utf-8")
    for section in ("Install and self-check", "Leader", "Enroll", "auto-claim", "Dashboard"):
        assert section in text
    for name in REQUIRED_TOP_LEVEL:
        assert f"madk {name}" in text, f"guide missing madk {name}"
    for name in REQUIRED_GITHUB:
        assert f"madk github {name}" in text, f"guide missing madk github {name}"
    assert "python -m madk_core.local_launcher" in text


def test_self_check_passes_offline(capsys):
    assert main(["self-check"]) == 0
    out = capsys.readouterr().out
    assert "self-check: OK" in out
    assert "[fail]" not in out


def test_self_check_json_is_bounded(capsys):
    assert main(["self-check", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["failed"] == 0
    names = {check["name"] for check in payload["checks"]}
    assert "command:madk self-check" in names
    assert "command:madk github auto-claim" in names
    assert "module:madk_core.overview" in names


def test_collect_checks_reports_no_secret_material():
    for check in collect_checks():
        assert set(check) == {"name", "status", "hint"}
        assert check["status"] in {"ok", "warn", "fail"}
