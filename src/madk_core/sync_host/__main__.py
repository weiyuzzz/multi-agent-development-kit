"""Local commands. No system installation or network listener."""

import argparse
import json
import sqlite3
from pathlib import Path

from . import _log, serve
from .store import AlreadyRunning, control, health


class Parser(argparse.ArgumentParser):
    def error(self, message):
        _log("invalid_arguments")
        raise SystemExit(2)


def main():
    parser = Parser()
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument(
        "command", choices=["run", "stop", "status", "offline", "online", "rebuild"]
    )
    args = parser.parse_args()
    try:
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
