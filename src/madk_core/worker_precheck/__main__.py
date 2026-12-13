"""单条派单领取预检。"""

import argparse
import json
from pathlib import Path

from madk_core.assignment_inbox.identity import WORKERS
from madk_core.assignment_inbox.team import ACCOUNTS, ISSUES
from madk_core.candidate_check.__main__ import _load

from . import identify, precheck, report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--account", choices=ACCOUNTS, required=True)
    parser.add_argument("--issue", type=int, choices=(*ISSUES, 53), required=True)
    parser.add_argument("--comment-id", type=int, required=True)
    parser.add_argument("--cache-dir", type=Path, required=True)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--mapping", type=Path)
    parser.add_argument("--project", type=Path)
    parser.add_argument("--revision")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--worker-id", choices=WORKERS)
    args = parser.parse_args(argv)
    if not 0 < args.comment_id < 2**63:
        parser.error("评论编号超出范围")
    try:
        mapping = _load(args.mapping) if args.mapping else None
        if args.mapping and not isinstance(mapping, dict):
            raise ValueError
    except (OSError, ValueError, RecursionError):
        result = identify(
            report("unknown", "映射不可读或格式错误。"),
            args.worker_id,
            args.account,
            args.issue,
            args.comment_id,
        )
    else:
        result = precheck(
            args.cache_dir,
            args.account,
            args.issue,
            args.comment_id,
            worker_id=args.worker_id,
            live=args.live,
            mapping=mapping,
            project=args.project,
            revision=args.revision,
        )
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(*result["checklist"], f"下一步 · {result['next_step']}", sep="\n")
    return {"blocked": 1, "unknown": 2, "needs_live_check": 3, "manual_check": 4}[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
