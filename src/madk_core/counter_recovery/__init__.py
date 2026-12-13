"""Read-only inspection of a single trusted local demo journal."""

import json
import re
from pathlib import Path

PHASES = ("prepared", "sent", "acknowledged", "exited")
MODES = ("before", "after", "unrecorded", "normal")


def _unique(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError("duplicate field")
    return obj


def inspect(path: Path):
    unknown = dict(version=1, phase="invalid", status="未知")
    try:
        if path.is_symlink() or not path.is_file():
            return unknown
        with path.open("rb") as source:
            raw = source.read(4097)
        if len(raw) > 4096 or not raw.endswith(b"\n"):
            return unknown
        lines = raw[:-1].split(b"\n")
        if not 1 <= len(lines) <= len(PHASES):
            return unknown
        for index, line in enumerate(lines):
            row = json.loads(line.decode("utf-8"), object_pairs_hook=_unique)
            if index == 0:
                command, target = row["command_id"], row["target_digest"]
                if not re.fullmatch("[0-9a-f]{32}", command) or not re.fullmatch(
                    "[0-9a-f]{64}", target
                ):
                    return unknown
            phase = PHASES[index]
            expected = dict(command_id=command, target_digest=target, phase=phase, action="stop")
            if phase == "acknowledged":
                expected["reply"] = "stopping"
            if phase == "exited":
                expected["exit_code"] = 0
                if type(row["exit_code"]) is not int:
                    return unknown
            if row != expected:
                return unknown
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return unknown
    return dict(version=1, phase=phase, status="确认退出" if phase == "exited" else "未知")
