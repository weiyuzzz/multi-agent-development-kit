"""Inspect only candidate notifications for the supervised Worker pilot."""

import argparse
import json
from pathlib import Path

from madk_core.assignment_inbox.identity import CLOUD, WORKERS

from . import inspect
from .team import ACCOUNTS, ISSUES, inspect_team


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, required=True)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--account", choices=ACCOUNTS)
    parser.add_argument("--issue", type=int, choices=(*ISSUES, 53))
    parser.add_argument("--worker-id", choices=WORKERS)
    args = parser.parse_args(argv)
    selected = args.issue if isinstance(args.issue, list) else [args.issue]
    if args.worker_id and not args.account or 53 in selected and args.worker_id != CLOUD:
        parser.error("请人工核实 Worker、账号及 Issue 范围")
    if (args.account is None) != (args.issue is None):
        parser.error("--account and --issue must be supplied together")
    if args.account is None:
        result = inspect(args.cache_dir, live=args.live)
    else:
        result = inspect_team(
            args.cache_dir,
            worker_id=args.worker_id,
            account=args.account,
            issue=args.issue,
            live=args.live,
        )
    print(json.dumps(result))
    return int(result["error_code"] is not None)


if __name__ == "__main__":
    raise SystemExit(main())
