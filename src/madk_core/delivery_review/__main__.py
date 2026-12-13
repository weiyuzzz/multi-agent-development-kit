import argparse
import json
import sys
from pathlib import Path

from madk_core.assignment_inbox.identity import WORKERS
from madk_core.receipt_observer.team import PROFILES

from . import review


def main(argv=None):
    parser = argparse.ArgumentParser(description="交付声明与当前 PR 只读核对")
    selector = parser.add_mutually_exclusive_group(required=True)
    selector.add_argument("--worker-id", choices=WORKERS)
    selector.add_argument("--account", choices=PROFILES)
    parser.add_argument("--issue", required=True, type=int)
    parser.add_argument("--comment-id", required=True, type=int)
    parser.add_argument("--cache-dir", required=True, type=Path)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    data = review(
        args.cache_dir,
        args.worker_id,
        args.issue,
        args.comment_id,
        live=args.live,
        account=args.account,
    )
    if args.json:
        print(json.dumps(data, ensure_ascii=False))
        return
    print("声明", data["declaration"]["reason"])
    for event in data["declaration"]["receipts"]:
        print(event["comment_id"], *event["statements"], event.get("pr", ""), event.get("sha", ""))
    row = data["current"]
    if row:
        print("当前 PR", row["pr"], row["head"], row["target"], "草稿", row["draft"])
        for cell, outcome in row["ci"].items():
            print(cell, outcome)
    else:
        print("当前 PR 未核实")
    print(data["status"], data["reason"])
    print("无合并权", "、".join(data["manual"]))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
