import re
import shlex
from pathlib import Path

from madk_core.cli import build_parser


def test_all_documented_commands_parse_offline():
    root = Path(__file__).resolve().parents[2]
    text = (root / "docs/live-recovery/README.md").read_text(encoding="utf-8")
    commands = [line for block in re.findall(r"~~~text\n(.*?)~~~", text, re.S)
                for line in block.splitlines()]
    assert len(commands) == 5
    parser = build_parser()
    for command in commands:
        program, *args = shlex.split(command)
        assert program == "madk"
        parser.parse_args(args)
