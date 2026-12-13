import argparse
import sqlite3
from pathlib import Path

from . import run


def main(argv=None):
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("action", choices=["start", "status", "stop"])
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--cycles", type=int, choices=[1, 2, 3], default=1)
    parser.add_argument("--interval", type=int, default=120)
    args = parser.parse_args(argv)
    if (
        args.interval < 120
        or (args.live and args.action != "start")
        or (not args.live and args.cycles != 1)
    ):
        parser.error("间隔至少 120 秒，仅 start --live 可多轮同步。")
    try:
        return run(args.state_dir, args.action, args.live, args.cycles, args.interval)
    except KeyboardInterrupt:
        print("操作中断，请查询状态。")
        return 130
    except (OSError, sqlite3.Error, ValueError, TypeError, OverflowError):
        print("状态未知，未强制停止。请检查目录、权限和锁，保留原件。")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
