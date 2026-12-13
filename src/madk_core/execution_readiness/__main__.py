import argparse
import json
import sys
from pathlib import Path

from . import report


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "参数无效，请使用 --help。\n")


def main():
    parser = Parser(description="离线预检，显式 --local 仅读取临时空白库及工具帮助")
    parser.add_argument("--local", action="store_true")
    parser.add_argument("--repo", type=Path)
    parser.add_argument("--head")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.local and not (args.repo and args.head):
        parser.error("missing inputs")
    data = report(local=args.local, root=args.repo, expected=args.head)
    if args.json:
        print(json.dumps(data, ensure_ascii=False))
    else:
        print("临时库", data["repository"], "Codex", data["codex"], data["version"])
        print("本机帮助可见项", "、".join(data["local_help"]) or "未核实")
        print("无执行权，仍需人工核实", "、".join(data["manual"]))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    main()
