"""只读观察公开派单回执。"""

import argparse
import json
from pathlib import Path

from madk_core.assignment_inbox.identity import WORKERS

from . import STATES, observe
from .team import PROFILES


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    selector = parser.add_mutually_exclusive_group(required=True)
    selector.add_argument("--worker-id", choices=WORKERS)
    selector.add_argument("--account", choices=PROFILES)
    parser.add_argument("--issue", required=True, type=int, choices=(26, 27, 28, 48, 52, 53))
    parser.add_argument("--comment-id", required=True, type=int)
    parser.add_argument("--cache-dir", required=True, type=Path)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if not 0 < args.comment_id < 2**63:
        parser.error("评论编号超出范围")
    result = observe(
        args.cache_dir,
        args.worker_id,
        args.issue,
        args.comment_id,
        live=args.live,
        account=args.account,
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print("本轮扫描" if args.live else "缓存历史", result["worker_id"], result["reason"])
        for event in result["receipts"]:
            print(event["comment_id"], "、".join(STATES[k] for k in event["statements"]))
            if "pr" in event:
                print(f"声明 PR #{event['pr']} · {event['sha']}")
    return 0 if result["status"] == "observed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
