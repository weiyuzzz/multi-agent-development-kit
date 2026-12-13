"""One supervised plan and offline file comparison. Never submit a task."""

import hashlib
import json
import os
import re
import sys
from pathlib import Path

from madk_core.host_session import execution_evidence as evidence

from . import report, repository
from .__main__ import Parser


def _binding(root):
    resolved = root.resolve(strict=True)
    stat = resolved.stat()
    return hashlib.sha256(
        os.fsencode(str(resolved)) + f":{stat.st_dev}:{stat.st_ino}".encode()
    ).hexdigest()


def _file(directory, root, number):
    if type(number) is not int or not 1 <= number <= 999999999:
        raise ValueError
    if directory.is_symlink() or directory.resolve().is_relative_to(root.resolve()):
        raise ValueError
    return directory / f"trial-{number}.json"


def _unique(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError
    return obj


def _read(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError
    with path.open("rb") as stream:
        data = stream.read(1048577)
    if not data or len(data) > 1048576:
        raise ValueError
    return data.decode("utf-8")


def _invalid_constant(_):
    raise ValueError


def _json(text):
    return json.loads(text, object_pairs_hook=_unique, parse_constant=_invalid_constant)


def _result(reason, **fields):
    return {
        "schema_version": 1,
        "reason": reason,
        "execution_authorized": False,
        "real_execution_verified": False,
        "retry": False,
        **fields,
    }


def plan(directory, root, number, head, timeout_ms, approval_recorded=False):
    path = _file(directory, root, number)
    if not re.fullmatch("[a-f0-9]{40}", head) or type(timeout_ms) is not int or timeout_ms <= 0:
        raise ValueError
    if path.exists() or path.is_symlink():
        return _result("重复编号")
    binding = _binding(root)
    before = report(local=True, root=root, expected=head)
    if (
        before["repository"] != "clean_blank"
        or before["codex"] != "help_present"
        or binding != _binding(root)
        or repository(root, head) != "clean_blank"
    ):
        return _result("预检未核实", before=before)
    record = {
        "version": 1,
        "number": number,
        "head": head,
        "binding": binding,
        "timeout_ms": timeout_ms,
        "approval_recorded": approval_recorded,
        "before": before,
    }
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        with path.open("x", encoding="utf-8") as stream:
            json.dump(record, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
    except FileExistsError:
        return _result("重复编号")
    return _result(
        "计划已保存，人工批准声明未核实" if approval_recorded else "计划已保存，未批准",
        before=before,
    )


def _receipt(path, expected_id):
    # Recognize only the narrow single-turn, single-message JSONL shape.
    rows = [_json(line) for line in _read(path).splitlines()]
    if len(rows) != 4 or [r["type"] for r in rows] != [
        "thread.started",
        "turn.started",
        "item.completed",
        "turn.completed",
    ]:
        return "unknown"
    if rows[0]["thread_id"] != expected_id:
        return "identity_mismatch"
    item = rows[2]["item"]
    if item["type"] != "agent_message" or item["text"] != evidence.EXPECTED_REPLY:
        return "unexpected_reply"
    if any("error" in row for row in rows):
        return "unknown"
    return "fields_match_only"


def check(directory, root, number, receipt, expected_id, audit=None):
    path = _file(directory, root, number)
    record = _json(_read(path))
    if (
        not isinstance(record, dict)
        or type(record.get("number")) is not int
        or record["number"] != number
        or record.get("version") != 1
        or type(record["version"]) is not int
        or not re.fullmatch("[a-f0-9]{40}", record["head"])
        or type(record["timeout_ms"]) is not int
        or record["timeout_ms"] <= 0
        or record["binding"] != _binding(root)
        or record["before"]["repository"] != "clean_blank"
        or record["before"]["codex"] != "help_present"
        or record["before"]["execution_authorized"] is not False
    ):
        return _result("计划或仓库不符")
    after = repository(root, record["head"])
    if record.get("approval_recorded") is not True:
        return _result("未批准", after=after)
    if not expected_id or expected_id.strip() != expected_id:
        return _result("缺独立编号", after=after)
    try:
        observed = _receipt(receipt, expected_id)
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        observed = "unknown"
    trace = "missing"
    if audit is not None:
        try:
            verdict = evidence.verify(
                _json(_read(audit)), expected_task_id=expected_id, timeout_ms=record["timeout_ms"]
            )
            trace = verdict.reason
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            trace = "unknown"
    if after != "clean_blank":
        reason = "仓库变化或未核实"
    elif observed != "fields_match_only":
        reason = "回执未核实"
    elif trace == "timeout":
        reason = "超时"
    elif trace == "missing":
        reason = "缺审计"
    else:
        reason = "仅核对文件，来源、审计覆盖及费用未核实"
    return _result(reason, after=after, receipt=observed, audit=trace)


def main(argv=None):
    parser = Parser(description="单次监督计划与文件核对，无执行入口")
    modes = parser.add_subparsers(dest="mode", required=True)
    create = modes.add_parser("plan")
    verify = modes.add_parser("check")
    for command in (create, verify):
        command.add_argument("--repo", type=Path, required=True)
        command.add_argument("--plans", type=Path, required=True)
        command.add_argument("--number", type=int, required=True)
    create.add_argument("--head", required=True)
    create.add_argument("--timeout-ms", type=int, required=True)
    create.add_argument("--approval-recorded", action="store_true")
    verify.add_argument("--receipt", type=Path, required=True)
    verify.add_argument("--expected-id", required=True)
    verify.add_argument("--audit", type=Path)
    args = parser.parse_args(argv)
    common = (args.plans, args.repo, args.number)
    try:
        if args.mode == "plan":
            result = plan(*common, args.head, args.timeout_ms, args.approval_recorded)
        else:
            result = check(*common, args.receipt, args.expected_id, args.audit)
    except (OSError, ValueError, KeyError, TypeError, RecursionError, RuntimeError, OverflowError):
        print(json.dumps(_result("输入或计划未核实"), ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
