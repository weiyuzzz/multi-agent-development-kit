import argparse
import sqlite3
import subprocess
from pathlib import Path

from . import LaunchError, console, workbench


def main(argv=None):
    parser = argparse.ArgumentParser(allow_abbrev=False, description="启动本机中文工作台")
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--web-dist", type=Path, default=Path("web/dist"))
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--cycles", type=int, default=1)
    parser.add_argument("--interval", type=int, default=120)
    parser.add_argument("--open", action="store_true")
    args = parser.parse_args(argv)
    try:
        with workbench(
            args.state_dir,
            args.web_dist,
            live=args.live,
            cycles=args.cycles,
            interval=args.interval,
        ) as demo:
            console(demo, args.open)
        print("工作台已停止。")
        return 0
    except KeyboardInterrupt:
        print("已中断，工作台已停止。")
        return 130
    except LaunchError as exc:
        print(exc)
    except (OSError, sqlite3.Error, ValueError, RuntimeError, subprocess.SubprocessError):
        print("启动或运行失败，请检查本机目录权限、Python 环境及端口。")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
