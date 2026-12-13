import argparse
import json
import sys
from pathlib import Path

from . import brief


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "参数无效，请核对输入。\n")


def main():
    parser = Parser(description="生成只供回读核对的 Worker 说明")
    parser.add_argument("--account", required=True)
    parser.add_argument("--worker-id")
    parser.add_argument("--issue", required=True, type=int)
    parser.add_argument("--comment-id", required=True, type=int)
    parser.add_argument("--cache-dir", required=True, type=Path)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    data = brief(
        args.cache_dir,
        args.account,
        args.issue,
        args.comment_id,
        worker_id=args.worker_id,
        live=args.live,
    )
    if args.json:
        print(json.dumps(data, ensure_ascii=False))
    elif "reason" in data:
        print(data["reason"])
    else:
        print(
            "{repository} · {worker} · #{issue} · {task} · 版本 {version}\n{url}\n{requirement}".format(
                **data["brief"]
            )
        )
    return int("brief" not in data)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
