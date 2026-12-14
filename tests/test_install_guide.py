"""Install guide + `madk self-check`: docs and CLI must not drift apart."""

import argparse
import json
import re
from pathlib import Path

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
