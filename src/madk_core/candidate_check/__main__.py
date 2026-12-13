"""在固定本地提交上核验指定的派单通知。"""

import argparse
import json
from pathlib import Path

from madk_core.assignment_inbox.identity import WORKERS
from madk_core.assignment_inbox.team import ACCOUNTS

from . import _result, check


def _load(path):
    with path.open("rb") as handle:
        raw = handle.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise ValueError
    return json.loads(raw, object_pairs_hook=_unique)


def _unique(pairs):
    document = dict(pairs)
    if len(document) != len(pairs):
        raise ValueError
    return document


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--notification", type=Path, required=True)
    parser.add_argument("--account", choices=ACCOUNTS, required=True)
    parser.add_argument("--comment-id", type=int, required=True)
    parser.add_argument("--mapping", type=Path)
    parser.add_argument("--project", type=Path)
    parser.add_argument("--revision")
    parser.add_argument("--worker-id", choices=WORKERS)
    args = parser.parse_args(argv)
    try:
        notification = _load(args.notification)
        mapping = _load(args.mapping) if args.mapping else None
        if args.mapping and not isinstance(mapping, dict):
            result = _result("unknown", "mapping_invalid")
        else:
            result = check(
                notification,
                args.account,
                args.comment_id,
                worker_id=args.worker_id,
                mapping=mapping,
                project=args.project,
                revision=args.revision,
            )
    except (OSError, ValueError, RecursionError):
        result = _result("unknown", "invalid_input")
    print(json.dumps(result, ensure_ascii=False))
    return {"blocked": 1, "unknown": 2, "needs_live_check": 3, "manual_check": 4}[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
