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
import shutil
import sys
from typing import Any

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
        help="Offline check that install, Leader, Worker and Dashboard pieces exist",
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
        "Reinstall MADK; the Dashboard overview module is missing.",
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
