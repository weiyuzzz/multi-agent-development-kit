"""Offline install self-check: verify this host can run the full MADK flow.

Read-only and network-free. It never prints credential values, tokens, proxy
URLs or raw command output; it only reports whether each prerequisite is
present. Required failures exit 2; optional gaps are warnings (exit 0).
See docs/INSTALL-GUIDE.md for the end-to-end setup this checks.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import stat
import sys
from pathlib import Path
from typing import Any
from urllib.parse import unquote

# Commands the install guide walks a new user through. The guide test pins
# this list against docs/INSTALL-GUIDE.md so docs and CLI cannot drift apart.
REQUIRED_TOP_LEVEL = (
    "doctor",
    "init",
    "validate-project",
    "start",
    "handoff",
    "submit",
    "github",
    "self-check",
)
REQUIRED_GITHUB = (
    "enroll",
    "whoami",
    "auto-claim",
    "leader-status",
    "poll",
    "publish-assignment",
    "verify-delivery",
    "release-delivery",
    "generate-agent-credential",
)


def add_self_check(commands: Any) -> None:
    parser = commands.add_parser(
        "self-check",
        help="Offline check that install, Leader, Worker and project monitoring exist",
    )
    parser.add_argument("--json", action="store_true", help="Emit bounded JSON instead of text")


def _subcommand_names(parser: argparse.ArgumentParser) -> set[str]:
    for action in parser._actions:  # argparse has no public introspection API
        if isinstance(action, argparse._SubParsersAction):
            return set(action.choices)
    return set()


def collect_checks() -> list[dict[str, Any]]:
    """Return bounded check records; no secrets, paths beyond tool names."""
    from .cli import build_parser  # lazy: cli imports this module

    checks: list[dict[str, Any]] = []

    def record(name: str, ok: bool, hint: str, *, required: bool = True) -> None:
        checks.append(
            {
                "name": name,
                "status": "ok" if ok else ("fail" if required else "warn"),
                "hint": "" if ok else hint,
            }
        )

    record(
        "python>=3.11",
        sys.version_info >= (3, 11),
        "Install Python 3.11 or newer and reinstall MADK into that interpreter.",
    )
    top = _subcommand_names(build_parser())
    for name in REQUIRED_TOP_LEVEL:
        record(f"command:madk {name}", name in top, f"Reinstall MADK; `madk {name}` is missing.")
    github_parser = None
    for action in build_parser()._actions:
        if isinstance(action, argparse._SubParsersAction):
            github_parser = action.choices.get("github")
    github = _subcommand_names(github_parser) if github_parser is not None else set()
    for name in REQUIRED_GITHUB:
        record(
            f"command:madk github {name}",
            name in github,
            f"Reinstall MADK; `madk github {name}` is missing.",
        )
    record(
        "module:madk_core.overview",
        importlib.util.find_spec("madk_core.overview") is not None,
        "Reinstall MADK; the project overview module is missing.",
    )
    record(
        "optional:yaml",
        importlib.util.find_spec("yaml") is not None,
        "Install the yaml extra for project.yml support: pip install 'madk-core[yaml]'.",
        required=False,
    )
    record(
        "optional:keyring",
        importlib.util.find_spec("keyring") is not None,
        "Install the device extra for native credential storage: pip install 'madk-core[device]'.",
        required=False,
    )
    record("tool:git", shutil.which("git") is not None, "Install Git and put it on PATH.", required=False)
    record(
        "tool:gh",
        shutil.which("gh") is not None,
        "Install GitHub CLI (gh) for device enrollment, or use --environment-credential on headless hosts.",
        required=False,
    )
    return checks


def self_check(args: argparse.Namespace) -> int:
    checks = collect_checks()
    failed = [c for c in checks if c["status"] == "fail"]
    warned = [c for c in checks if c["status"] == "warn"]
    if args.json:
        print(
            json.dumps(
                {
                    "ok": not failed,
                    "checks": checks,
                    "failed": len(failed),
                    "warnings": len(warned),
                }
            )
        )
    else:
        for check in checks:
            line = f"[{check['status']}] {check['name']}"
            if check["hint"]:
                line += f" — {check['hint']}"
            print(line)
        print(
            f"self-check: {'OK' if not failed else 'FAILED'} "
            f"({len(checks) - len(failed) - len(warned)} ok, "
            f"{len(warned)} warnings, {len(failed)} failed)"
        )
        print("Next: follow docs/INSTALL-GUIDE.md; run `madk doctor` for connectivity checks.")
    return 2 if failed else 0


_MAP_REFERENCE = re.compile(
    r"`(?P<code>[^`]+)`|(?:\]\(\s*|^\s*\[[^\]]+\]:\s*)(?:<([^>]+)>|([^\s)]+))"
)


def _references(text: str):
    """Recognize the map's small Markdown subset without parsing example blocks."""
    fence = None
    for line in text.splitlines():
        stripped = line.lstrip()
        if fence:
            if stripped.startswith(fence) and not stripped.strip(fence[0]).strip():
                fence = None
            continue
        marker = re.match(r"`{3,}|~{3,}", stripped)
        if marker:
            fence = marker[0]
            continue
        for match in _MAP_REFERENCE.finditer(line):
            code, angle, link = match.groups()
            raw = code or angle or link
            if raw.lower().startswith(("https://", "http://", "mailto:", "#")):
                continue
            if code and (
                any(c.isspace() for c in code)
                or not ("/" in code or re.search(r"\.[a-zA-Z][\w-]*$", code))
            ):
                continue
            path = unquote(re.split(r"[?#]", raw, maxsplit=1)[0])
            if path:
                yield path


def _local_entry(root: Path, name: str) -> Path | None:
    """Reject absolute paths, parent traversal and links before visiting descendants."""
    if name.startswith("/") or any(c in name for c in "\\:\x00"):
        return None
    path = root
    for part in name.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            return None
        path /= part
        try:
            info = path.lstat()
        except OSError:
            return None
        if stat.S_ISLNK(info.st_mode) or (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            return None
    return path


def _init_available(root: Path) -> bool:
    names = ["init.sh", "init"]
    if os.name == "nt":
        names.extend(["init.ps1", "init.cmd"])
    for name in names:
        path = _local_entry(root, name)
        try:
            if not path or not path.is_file() or not os.access(path, os.X_OK):
                continue
            with path.open("rb") as stream:
                first = stream.readline(512)
                if path.suffix in (".ps1", ".cmd"):
                    if first.strip() or stream.read(512).strip():
                        return True
                elif first.startswith(b"#!") and first[2:].strip() and b"\r" not in first:
                    return True
        except OSError:
            continue
    return False


def check_repo(root: Path) -> dict[str, Any]:
    """Inspect only project knowledge entry points. Never run repository code."""
    issues = []

    def report(code, path, fix):
        issues.append({"code": code, "path": path, "fix": fix})

    try:
        directory = root.is_dir()
    except OSError:
        directory = False
    if not directory:
        report("invalid_root", ".", "Pass an existing business repository directory.")
        return {"ok": False, "issues": issues}

    plans = "docs/exec-plans/"
    for folder in ("active", "completed"):
        entry = _local_entry(root, plans + folder)
        if not entry or not entry.is_dir():
            report(
                "missing_directory",
                plans + folder,
                "Create this directory and track a file inside.",
            )
    debt = plans + "tech-debt-tracker.md"
    tracker = _local_entry(root, debt)
    if not tracker or not tracker.is_file():
        report("missing_file", debt, "Create this file in the repository.")

    if not _init_available(root):
        report(
            "invalid_init",
            "init.sh",
            "Add init.sh with a shebang and LF endings, then chmod +x init.sh. Windows also supports init.ps1 or init.cmd.",
        )

    guide = _local_entry(root, "AGENTS.md")
    if not guide or not guide.is_file():
        report(
            "missing_file", "AGENTS.md", "Add a root AGENTS.md linking to project documentation."
        )
    else:
        try:
            text = guide.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError):
            report("unreadable_map", "AGENTS.md", "Provide a readable UTF-8 file.")
        else:
            if not text.strip():
                report("empty_map", "AGENTS.md", "Add a map linking to project documentation.")
            if len(text.splitlines()) > 100:
                report("long_map", "AGENTS.md", "Move details to docs/ and keep at most 100 lines.")
            for name in dict.fromkeys(_references(text)):
                if not _local_entry(root, name):
                    report(
                        "invalid_reference",
                        name,
                        "Fix AGENTS.md to point to an existing repository-relative path without symlinks or traversal.",
                    )

    return {"ok": not issues, "issues": issues}
