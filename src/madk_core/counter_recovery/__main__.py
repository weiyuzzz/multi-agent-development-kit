import argparse
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from . import MODES, inspect


def trial(mode, destination):
    if mode not in MODES:
        raise ValueError("invalid trial")
    script = Path(__file__).resolve().with_name("_parent.py")
    with TemporaryDirectory(prefix="madk-recovery-") as directory:
        with subprocess.Popen(
            [sys.executable, "-I", "-S", str(script), mode], cwd=directory,
            env={}, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        ) as parent:
            try:
                code = parent.wait(timeout=10)
            except subprocess.TimeoutExpired:
                parent.kill()
                parent.wait()
                raise
            # communicate drains the shared pipe until all writers close it.
            parent.communicate(timeout=10)
            if code != dict(before=41, after=42, unrecorded=43, normal=0)[mode]:
                raise RuntimeError("unexpected parent result")
        data = (Path(directory) / "journal.jsonl").read_bytes()
        with destination.open("xb") as output:
            output.write(data)
    return dict(parent_exit=code, pipe_eof=True, **inspect(destination))


def main():
    parser = argparse.ArgumentParser(description="固定计数器中断试验及只读检查")
    sub = parser.add_subparsers(required=True, dest="operation")
    demo = sub.add_parser("demo")
    demo.add_argument("mode", choices=MODES)
    demo.add_argument("file", type=Path)
    read = sub.add_parser("inspect")
    read.add_argument("file", type=Path)
    read.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.operation == "inspect":
        result = inspect(args.file)
        if not args.json:
            print("计数器退出状态", result["status"], "记录阶段", result["phase"])
            return
    else:
        try:
            result = trial(args.mode, args.file)
        except (OSError, RuntimeError, subprocess.SubprocessError):
            parser.exit(2, "试验未核实，状态未知。请使用新的输出文件。\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    main()
