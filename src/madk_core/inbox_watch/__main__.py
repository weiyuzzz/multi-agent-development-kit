"""在本机查看有限次 GitHub 派单提醒。"""

import argparse
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from madk_core.assignment_inbox import TIMESTAMP
from madk_core.assignment_inbox.identity import CLOUD, WORKERS

from . import MIN_INTERVAL, WatchError, acknowledge, watch
from .team import ACCOUNTS, ISSUES, acknowledge_team, watch_team


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--live", action="store_true")
    mode.add_argument("--ack", nargs=2, metavar=("COMMENT_ID", "UPDATED_AT"))
    parser.add_argument("--rounds", type=int, choices=range(1, 4))
    parser.add_argument("--interval", type=int)
    parser.add_argument("--account", choices=ACCOUNTS)
    parser.add_argument("--issue", type=int, choices=(*ISSUES, 53), action="append")
    parser.add_argument("--worker-id", choices=WORKERS)
    args = parser.parse_args(argv)
    selected = args.issue if isinstance(args.issue, list) else [args.issue]
    if args.worker_id and not args.account or 53 in selected and args.worker_id != CLOUD:
        parser.error("请人工核实 Worker、账号及 Issue 范围")
    if (args.account is None) != (args.issue is None):
        parser.error("--account 和 --issue 必须一起指定")
    if args.ack and args.issue and len(args.issue) != 1:
        parser.error("团队模式的 --ack 必须指定一个 Issue")
    if not args.live and (args.rounds is not None or args.interval is not None):
        parser.error("--rounds 和 --interval 仅用于 --live")
    if args.interval is not None and args.interval < MIN_INTERVAL:
        parser.error("--interval 至少为 120 秒")
    if args.ack:
        identifier, updated = args.ack
        try:
            comment_id = int(identifier)
            if not 0 < comment_id < 2**63 or not TIMESTAMP.fullmatch(updated):
                raise ValueError
            datetime.fromisoformat(updated)
        except ValueError:
            parser.error("--ack 需要有效的评论 ID 和 UTC 更新时间")
    try:
        if args.ack:
            if args.account:
                acknowledge_team(
                    args.cache_dir,
                    args.account,
                    args.issue[0],
                    (comment_id, updated),
                    worker_id=args.worker_id,
                )
            else:
                acknowledge(args.cache_dir, (comment_id, updated))
            return 0
        options = {
            "live": args.live,
            "rounds": args.rounds or 1,
            "interval": args.interval if args.interval is not None else MIN_INTERVAL,
        }
        if args.account:
            return watch_team(
                args.cache_dir, args.account, args.issue, worker_id=args.worker_id, **options
            )
        return watch(args.cache_dir, **options)
    except KeyboardInterrupt:
        print("检查已中断，未读提醒保留在本地。", file=sys.stderr, flush=True)
        return 130
    except WatchError as exc:
        print(exc, file=sys.stderr)
        return 1
    except (OSError, sqlite3.Error):
        print("无法读取或更新本地提醒记录。", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
