"""单次检查工具库开放 PR，导出完整报告及中文摘要。"""

import argparse
import sqlite3
import sys
from pathlib import Path

from . import check


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--cache-dir", type=Path, help="只读已有进度缓存")
    mode.add_argument("--live", action="store_true", help="匿名查询开放 PR 和 CI 一次")
    parser.add_argument("--output", type=Path, required=True, help="批量检查专用的本地目录")
    args = parser.parse_args(argv)
    try:
        return check(**vars(args))
    except KeyboardInterrupt:
        print("批量检查已中断，请核对 CURRENT 指向的完整版本。", file=sys.stderr)
        return 130
    except (OSError, sqlite3.Error, ValueError, TypeError, RuntimeError, OverflowError):
        print("状态未知，请检查目录占用、权限和游标完整性。", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
