"""按 Worker 查看派单待办清单。"""

import argparse
import json
import sys
from pathlib import Path

from madk_core.assignment_inbox.identity import WORKERS
from madk_core.assignment_inbox.team import ACCOUNTS, ISSUES

from . import triage, valid_scope


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, required=True)
    parser.add_argument("--account", choices=ACCOUNTS, required=True)
    parser.add_argument("--issue", type=int, choices=(*ISSUES, 53), required=True)
    parser.add_argument("--worker-id", choices=WORKERS)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if not valid_scope(args.account, args.issue, args.worker_id):
        parser.error("共用账号须指定 mac 与 #52 或 cloud-codex-02 与 #53，其他账号使用原有范围。")
    result = triage(
        args.cache_dir, args.account, args.issue, worker_id=args.worker_id, live=args.live
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        source = {
            "refreshed": "本轮扫描后回读",
            "cache": "本地缓存，可能过期",
            "unknown": "读取失败或缓存变化，状态未知",
        }
        print(
            args.account,
            args.worker_id or ACCOUNTS[args.account],
            f"#{args.issue}",
            source[result["source"]],
        )
        print(result["warning"])
        for item in result["items"]:
            label = item["label"]
            if item["stage"] == "reserved" and item["state"] == "unknown":
                label = "预留 · 历史未知"
            print(label, item["task_id"], item["updated_at"], item["url"])
        if not result["items"] and result["source"] != "unknown":
            print("当前缓存中没有可见候选。")
    return 2 if result["source"] == "unknown" else 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if not stream.isatty():
            stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
