import argparse
import json
import sys
from pathlib import Path

from . import timeline


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "参数无效，请使用 --help 查看用法。\n")


def main():
    parser = Parser(description="查看本地 JSONL 快照副本")
    parser.add_argument("copy", type=Path)
    for name in ("project", "task", "session"):
        parser.add_argument("--" + name)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        result = timeline(args.copy, project=args.project, task=args.task, session=args.session)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        parser.exit(2, "无法读取副本或快照格式无效。\n")
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
        return
    print(f"指令 {result['count']} 条 · {result['status']}")
    for row in result["commands"]:
        channel = "直达" if row["channel"] == "direct" else "Leader 下发"
        print(row["issued_at"] or "时间缺失", row["scope"], row["id"], channel, row["action"], "发出")
        for obs in row["observations"]:
            print("  Worker", obs["worker"], "Leader", obs["leader"], "尝试", obs["attempts"])
        if row["issues"]:
            print("  待复核", "、".join(row["issues"]))


if __name__ == "__main__":
    # CLI only. Redirected pipes and files use the same UTF-8 contract.
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    main()
