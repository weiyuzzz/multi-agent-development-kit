"""Bounded review observations with a single, atomic publication point."""

import json
import os
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from ..review_inbox import classify, observe
from ..review_inbox.__main__ import _load, _save

_CHANGES = {"new": "新增 PR", "updated": "HEAD 更新", "status_changed": "CI 或审核信息变化"}
_COMPLETE = {"draft", "closed", "other_target", "ci_not_success", "cache_without_ci"}


def _previous(root):
    pointer = root / "CURRENT"
    if pointer.is_symlink():
        raise ValueError
    if not pointer.exists():
        return {}
    name = pointer.read_text(encoding="utf-8").strip()
    if not re.fullmatch("review-[0-9a-f]{32}", name):
        raise ValueError
    folder = root / name
    if folder.is_symlink():
        raise ValueError
    for file in ("report.json", "summary.txt", "cursor.json"):
        path = folder / file
        if path.is_symlink() or not path.is_file():
            raise ValueError
    return _load(folder / "cursor.json")


def _write(path, text):
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(text)
        stream.flush()
        os.fsync(stream.fileno())


def _publish(root, report, summary, seen):
    # Readers resolve CURRENT once. Until replace succeeds the entire old set
    # remains authoritative, even if the process dies between individual writes.
    folder = root / ("review-" + uuid4().hex)
    stage = root / ("." + folder.name)
    stage.mkdir(mode=0o700)
    _write(stage / "report.json", json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    _write(stage / "summary.txt", summary)
    _save(stage / "cursor.json", seen)
    stage.rename(folder)
    pending = root / (folder.name + ".tmp")
    _write(pending, folder.name + "\n")
    os.replace(pending, root / "CURRENT")
    return folder.name


def _summary(report):
    rows = report["items"]
    lines = [f"待审观测 {report['observed_at']}，共 {len(rows)} 项，需人工核查。"]
    for row in rows:
        if row["change"] == "duplicate":
            continue
        ci = "未知" if report["source"] == "cache" else ("本轮检查通过" if row["green"] else "需核查")
        flags = []
        if row["draft"]:
            flags.append("草稿")
        if "closed" in row["reasons"]:
            flags.append("已关闭")
        if row["target"] == "other":
            flags.append("非 main")
        lines.append(
            " · ".join([_CHANGES[row["change"]], f"#{row['pr']}", row["head"], f"CI {ci}", *flags])
        )
    if len(lines) == 1:
        lines.append("本轮无新增或变化。")
    return "\n".join(lines) + "\n"


def _problem(report):
    if report["error"]:
        return report["error"]
    for row in report["items"]:
        for reason in row["reasons"]:
            if reason not in _COMPLETE:
                return reason
        if report["source"] == "live" and {"unknown", "missing"}.intersection(row["ci"].values()):
            return "unknown_job"
    return None


def watch(*, output: Path, cache_dir=None, live=False, pr=None, cycles=1, interval=120):
    if (
        live == (cache_dir is not None)
        or live != (pr is not None)
        or (live and (type(pr) is not int or not 0 < pr < 2**63))
        or type(cycles) is not int
        or not 1 <= cycles <= 2
        or type(interval) is not int
        or interval < 120
    ):
        raise ValueError
    lock = output / "watch-lock.db"
    if (
        output.is_symlink()
        or lock.is_symlink()
        or (cache_dir is not None and output.resolve().is_relative_to(cache_dir.resolve()))
    ):
        raise ValueError
    output.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(lock, timeout=0)) as db:
        db.execute("BEGIN IMMEDIATE")
        seen = _previous(output)
        for index in range(cycles):
            if index:
                time.sleep(interval)
            report = observe(cache_dir, live=live, number=pr)
            error = _problem(report)
            if error:
                print(
                    f"本轮状态未知（{error}），未发布新报告，历史结果不可作为当前依据。", flush=True
                )
                return 1
            seen = classify(report, seen)
            summary = _summary(report)
            name = _publish(output, report, summary, seen)
            print(f"{name}/report.json\n{summary}", end="", flush=True)
    return 0
