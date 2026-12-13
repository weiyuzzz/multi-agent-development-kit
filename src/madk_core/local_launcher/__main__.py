import argparse
import sqlite3
import subprocess
from pathlib import Path

from . import LaunchError, console, workbench
from .review_mode import ReviewError, review_mode


def main(argv=None):
    parser = argparse.ArgumentParser(allow_abbrev=False, description="启动本机中文工作台")
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--web-dist", type=Path, default=Path("web/dist"))
    parser.add_argument("--concurrent", action="store_true", help="配合 --live，面板就绪后并行同步")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--cycles", type=int, default=1)
    parser.add_argument("--interval", type=int, default=120)
    parser.add_argument("--open", action="store_true")
    parser.add_argument(
        "--browser-session", action="store_true", help="打开独立配对入口，需私人终端确认"
    )
    parser.add_argument("--review-dir", type=Path, help="独立的只读报告目录，需启用浏览器配对")
    args = parser.parse_args(argv)
    try:
        with review_mode(
            args.review_dir,
            state=args.state_dir,
            dist=args.web_dist,
            browser_session=args.browser_session,
        ):
            return _run(args)
    except ReviewError as exc:
        print(exc)
        return 1


def _run(args):
    try:
        with workbench(
            args.state_dir,
            args.web_dist,
            browser_session=args.browser_session,
            live=args.live,
            concurrent=args.concurrent,
            cycles=args.cycles,
            interval=args.interval,
        ) as demo:
            console(
                demo,
                args.open,
                concurrent=(args.state_dir, args.cycles, args.interval)
                if args.concurrent
                else None,
            )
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
