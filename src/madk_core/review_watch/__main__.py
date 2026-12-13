"""有限次本机待审提醒和报告导出。"""

import argparse
import sqlite3
import sys
from pathlib import Path

from . import watch


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--cache-dir", type=Path)
    source.add_argument("--live", action="store_true", help="仅匿名读取指定公开 PR，须配合 --pr")
    parser.add_argument("--pr", type=int)
    parser.add_argument("--output", type=Path, required=True, help="独立报告及游标目录")
    parser.add_argument("--cycles", type=int, choices=(1, 2), default=1)
    parser.add_argument("--interval", type=int, default=120, help="两轮间隔秒数，至少 120")
    args = parser.parse_args(argv)
    try:
        return watch(**vars(args))
    except KeyboardInterrupt:
        print("已中断，请以 CURRENT 指向的完整报告为准。", file=sys.stderr)
        return 130
    except (
        OSError,
        OverflowError,
        sqlite3.Error,
        TypeError,
        ValueError,
        RecursionError,
        RuntimeError,
    ):
        print("状态未知，请检查参数、目录占用和游标完整性。", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
