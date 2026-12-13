"""Local commands. No system installation or network listener."""

import argparse
import json
import sqlite3
from pathlib import Path

from . import _log, serve
from .public import metadata
from .registry import recover
from .store import AlreadyRunning, control, health


class Parser(argparse.ArgumentParser):
    def error(self, message):
        _log("invalid_arguments")
        raise SystemExit(2)


def main():
    parser = Parser()
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument(
        "command",
        choices=[
            "start",
            "run",
            "stop",
            "status",
            "offline",
            "online",
            "rebuild",
            "registry-recover",
            "github-check",
            "github-status",
        ],
    )
    args = parser.parse_args()
    try:
        if args.command == "start":
            from .windows import start

            return start(args.state_dir)
        if args.command in ("github-check", "github-status"):
            result = metadata(args.state_dir, check=args.command == "github-check")
            print(json.dumps(result))
            return int(args.command == "github-check" and result["status"] != "reachable")
        if args.command == "registry-recover":
            result = recover(args.state_dir)
            print(json.dumps(result))
            return int(result["rejected"] > 0)
        if args.command in ("run", "rebuild"):
            return serve(args.state_dir, rebuild=args.command == "rebuild")
        if args.command != "status":
            control(args.state_dir, args.command)
        print(json.dumps(health(args.state_dir)))
        return 0
    except AlreadyRunning:
        _log("already_running")
        return 2
    except (ValueError, OSError, sqlite3.Error):
        _log("check_state_directory")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
