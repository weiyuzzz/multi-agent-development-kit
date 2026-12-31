"""单次检查工具库开放 PR，导出完整报告及中文摘要。"""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from ..review_inbox import Incomplete, ready_batch
from . import check


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--cache-dir", type=Path, help="只读已有进度缓存")
    mode.add_argument("--live", action="store_true", help="匿名查询开放 PR 和 CI 一次")
    dest = parser.add_mutually_exclusive_group(required=True)
    dest.add_argument(
        "--next",
        type=int,
        choices=(1, 2, 3),
        nargs="?",
        const=3,
        help="仅在线列出下一批候选，不推进游标",
    )
    dest.add_argument("--output", type=Path, help="批量检查专用的本地目录")
    parser.add_argument("--page", type=int, help="按创建时间升序选择候选页，每页最多十项")
    args = parser.parse_args(argv)
    if args.page is not None and (args.next is None or args.page < 1):
        parser.error("--page requires --next and a positive page number")
    if args.next is not None and not args.live:
        parser.error("--next requires --live")
    try:
        if args.next is not None:
            print(json.dumps(ready_batch(args.next, args.page or 1)))
            return 0
        return check(output=args.output, cache_dir=args.cache_dir, live=args.live)
    except (Incomplete, KeyError, AttributeError):
        print("候选核对不完整，未发布送审清单。", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("批量检查已中断，请核对 CURRENT 指向的完整版本。", file=sys.stderr)
        return 130
    except (OSError, sqlite3.Error, ValueError, TypeError, RuntimeError, OverflowError):
        print("状态未知，请检查目录占用、权限和游标完整性。", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
