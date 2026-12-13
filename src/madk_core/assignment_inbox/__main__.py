"""Inspect only candidate notifications for the supervised Worker pilot."""

import argparse
import json
from pathlib import Path

from . import inspect
from .team import ACCOUNTS, ISSUES, inspect_team


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, required=True)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--account", choices=ACCOUNTS)
    parser.add_argument("--issue", type=int, choices=ISSUES)
    args = parser.parse_args(argv)
    if (args.account is None) != (args.issue is None):
        parser.error("--account and --issue must be supplied together")
    if args.account is None:
        result = inspect(args.cache_dir, live=args.live)
    else:
        result = inspect_team(args.cache_dir, account=args.account, issue=args.issue, live=args.live)
    print(json.dumps(result))
    return int(result["error_code"] is not None)


if __name__ == "__main__":
    raise SystemExit(main())
