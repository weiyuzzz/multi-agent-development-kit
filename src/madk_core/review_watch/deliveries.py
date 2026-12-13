"""Bounded foreground delivery reminders for one public Worker scope."""

import argparse
import hashlib
import json
import re
import sqlite3
import sys
import time
from contextlib import closing
from http.client import HTTPException
from pathlib import Path

from madk_core import receipt_observer as receipts
from madk_core import review_inbox as inbox
from madk_core.assignment_inbox import InboxError
from madk_core.assignment_inbox.identity import CLOUD, MAC
from madk_core.delivery_review.public import comments
from madk_core.receipt_observer.team import PROFILES

from . import _previous, _publish

SCOPES = {MAC: (52,), CLOUD: (53,), **{k: v[1] for k, v in PROFILES.items()}}


def _scan(worker, issue):
    rows, tasks = receipts._scan(issue, worker, comments(issue))
    snapshot = [
        (
            r["id"],
            r.get("user") and (r["user"].get("id"), r["user"].get("login")),
            r.get("created_at"),
            r["updated_at"],
            r["body"],
        )
        for r in rows
    ]
    items = []
    for cid, task in tasks.items():
        reason, events = receipts._associate(rows, tasks, cid, worker)
        delivery = next((e for e in events if "DELIVERED" in e["statements"]), None)
        if not delivery and reason in ("observed", "missing"):
            continue
        item = {
            "assignment": cid,
            "task": task,
            "events": events,
            "reason": reason,
            "status": "未核",
            "current": None,
        }
        if delivery:
            item.update(pr=delivery.get("pr"), sha=delivery.get("sha"))
        items.append(item)
    items.sort(key=lambda x: max((e["comment_id"] for e in x["events"]), default=0), reverse=True)
    return snapshot, items


def _check(item):
    number = item["pr"]
    report = inbox.observe(live=True, number=number)
    if report["error"] or len(report["items"]) != 1:
        raise inbox.Incomplete(report["error"] or "missing")
    row = report["items"][0]
    pr, _ = inbox._get(f"pulls/{number}")
    state = "closed" if "closed" in row["reasons"] else "open"
    if (
        report["repository"] != inbox.REPO
        or row["pr"] != number
        or inbox._identity(pr) != (number, row["head"], row["draft"], row["target"], state)
        or any(pr[s]["repo"]["full_name"] != inbox.REPO for s in ("head", "base"))
    ):
        raise inbox.Incomplete("pr_drift")
    item["current"] = {k: row[k] for k in ("head", "draft", "target", "ci", "reasons")}
    if item["sha"] != row["head"]:
        item["reason"] = "head_drift"
    elif state == "closed":
        item["status"] = "已关闭历史"
    elif (
        row["target"] != "main"
        or not row["green"]
        or row["ci"] != dict.fromkeys(inbox.CELLS, "success")
    ):
        item["reason"] = "review_incomplete"
    else:
        item["status"] = "草稿待审" if row["draft"] else "开放待审"


def collect(worker, issue):
    snapshot, items = _scan(worker, issue)
    remaining = 2
    for item in items:
        if item["reason"] != "observed" or not item.get("sha"):
            continue
        if worker in PROFILES:
            item["reason"] = "declaration_only"
        elif not remaining:
            item["reason"] = "request_budget"
        else:
            remaining -= 1
            _check(item)
    if _scan(worker, issue)[0] != snapshot:
        raise inbox.Incomplete("receipt_drift")
    return items


def _round(root, worker, issue):
    old = _previous(root)
    items = collect(worker, issue)
    seen = {}
    changes = []
    for item in items:
        key = str(item["assignment"])
        digest = hashlib.sha256(json.dumps(item, sort_keys=True).encode()).hexdigest()
        seen[key] = {"head": item.get("sha") or "0" * 40, "digest": digest}
        if old.get(key) != seen[key]:
            changes.append(item)
    removed = sorted(set(old) - set(seen))
    if changes or removed or not (root / "CURRENT").exists():
        report = {
            "version": 1,
            "worker": worker,
            "issue": issue,
            "items": items,
            "merge_authorized": False,
        }
        _publish(root, report, json.dumps(report, ensure_ascii=False) + "\n", seen)
    if changes or removed:
        print(
            json.dumps({"交付变化": changes, "不再可见需复核": removed}, ensure_ascii=False),
            flush=True,
        )


def watch(output, worker, issue, *, live=False, cycles=1, interval=120):
    if issue not in SCOPES.get(worker, ()) or cycles not in (1, 2) or not 120 <= interval <= 86400:
        raise ValueError
    root = output / f"deliveries-{worker}-{issue}"
    lock = root / "watch-lock.db"
    if output.is_symlink() or root.is_symlink() or lock.is_symlink():
        raise ValueError
    if not live:
        if not (root / "CURRENT").exists():
            print("无本地历史，当前未核")
            return
        pointer = root / "CURRENT"
        name = pointer.read_text(encoding="utf-8") if not pointer.is_symlink() else ""
        if not re.fullmatch("review-[0-9a-f]{32}", name.strip()):
            raise ValueError
        _previous(root)
        if not name or pointer.read_text(encoding="utf-8") != name:
            raise ValueError
        data = json.loads((root / name.strip() / "report.json").read_text(encoding="utf-8"))
        print("仅历史，当前未核", json.dumps(data, ensure_ascii=False))
        return
    root.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(lock, timeout=0)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        for index in range(cycles):
            if index:
                time.sleep(interval)
            _round(root, worker, issue)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", choices=list(SCOPES), required=True)
    parser.add_argument("--issue", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--cycles", type=int, default=1)
    parser.add_argument("--interval", type=int, default=120)
    args = parser.parse_args(argv)
    try:
        watch(**vars(args))
    except KeyboardInterrupt:
        return 130
    except (
        OSError,
        HTTPException,
        sqlite3.Error,
        InboxError,
        inbox.Incomplete,
        ValueError,
        TypeError,
        KeyError,
        RecursionError,
        OverflowError,
    ):
        print("未核，核对范围、网络、回读结果及本地锁。")
        return 2
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
