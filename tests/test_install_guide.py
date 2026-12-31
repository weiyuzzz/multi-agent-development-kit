"""Install guide + `madk self-check`: docs and CLI must not drift apart."""

import argparse
import json
import re
import shlex
from pathlib import Path
from types import SimpleNamespace

import pytest

from madk_core import worker
from madk_core.cli import build_parser, main
from madk_core.config import load_document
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
    assert "--require-smoke" in commands[1]
    adapter = SimpleNamespace(load_project_config=lambda: config)
    assert worker._smoke_command(adapter, "OWNER/BUSINESS", "main") == [
        "python", "-B", "-m", "unittest", "tests.test_health",
    ]
    assert config["policies"]["dispatch"] == {"version": "1.0", "paused": True, "outcomes": {}}
    assert json.loads((root / "agents.json").read_bytes())["agents"] == []
    assert json.loads((root / "snapshots/current.json").read_bytes())["assignments"] == []
    assert (root / "events/events.jsonl").read_bytes() == b""


def _init(path):
    return [
        "init", str(path), "--project-id", "demo", "--name", "Demo",
        "--leader-agent-id", "leader", "--repository", "owner/repo",
    ]


@pytest.mark.parametrize(
    "value",
    ["invalid", "null", '"cmd"', "[]", "[1]", '[" "]', '["cmd", "x\\ny"]', '["cmd", "x\\u0000y"]'],
)
def test_bad_smoke_command_leaves_no_partial_project(tmp_path, value, capsys):
    assert main(_init(tmp_path) + ["--smoke-command", value]) == 2
    assert "smoke" in capsys.readouterr().err
    assert not (tmp_path / ".madk").exists()


def test_empty_default_branch_rejected_before_init(tmp_path):
    assert main(_init(tmp_path) + ["--default-branch", " "]) == 2
    assert not (tmp_path / ".madk").exists()


@pytest.mark.parametrize("use_json", [True, False])
def test_init_records_trusted_argv_only(tmp_path, use_json):
    if not use_json:
        pytest.importorskip("yaml")
    flags = ["--json"] if use_json else []
    marker = tmp_path / "must not run"
    argv = ["python", "-c", f"from pathlib import Path; Path({str(marker)!r}).touch()"]
    assert main(_init(tmp_path) + flags + [
        "--default-branch", "trunk", "--smoke-command", json.dumps(argv),
    ]) == 0
    path = tmp_path / ".madk" / ("project.json" if use_json else "project.yml")
    assert main(["validate-project", str(path), "--require-smoke"]) == 0
    config = load_document(path)
    assert config["repositories"][0]["default_branch"] == "trunk"
    assert config["repositories"][0]["smoke_command"] == argv
    assert config["policies"]["dispatch"]["paused"]
    assert not marker.exists()


def test_strict_check_is_opt_in_and_checks_every_repository(tmp_path, capsys):
    assert main(_init(tmp_path) + ["--json"]) == 0
    assert "--require-smoke" in capsys.readouterr().err
    path = tmp_path / ".madk/project.json"
    check = ["validate-project", str(path)]
    assert main(check) == 0
    assert main(check + ["--require-smoke"]) == 1
    assert "repositories[0].smoke_command" in capsys.readouterr().out
    config = load_document(path)
    first = config["repositories"][0]
    first["smoke_command"] = ["python", "init"]
    config["repositories"].append(dict(first, full_name="Owner/REPO", default_branch=" "))
    path.write_text(json.dumps(config), encoding="utf-8")
    before = path.read_bytes()
    assert main(check + ["--require-smoke"]) == 1
    output = capsys.readouterr().out
    assert "duplicated" in output and "repositories[1].default_branch" in output
    assert path.read_bytes() == before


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
        if command == "madk --version":
            with pytest.raises(SystemExit) as result:
                parser.parse_args(["--version"])
            assert result.value.code == 0
            continue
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
    for section in ("Install and self-check", "Leader", "Enroll", "auto-claim", "Desktop"):
        assert section in text
    for name in REQUIRED_TOP_LEVEL:
        assert f"madk {name}" in text, f"guide missing madk {name}"
    for name in REQUIRED_GITHUB:
        assert f"madk github {name}" in text, f"guide missing madk github {name}"
    assert "v3-desktop/D01.zh-CN.md" in text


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
