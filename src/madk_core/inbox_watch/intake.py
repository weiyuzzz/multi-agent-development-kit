"""Foreground discovery of a single new notice for manual verification."""

import argparse
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from madk_core.assignment_inbox import ENDPOINT, _page
from madk_core.assignment_inbox.team import inspect_team
from madk_core.worker_brief import evaluate_snapshot
from madk_core.worker_triage import triage, valid_scope

from . import MIN_INTERVAL, WatchError, _exclusive
from .team import _before, _commit, _scope, _store, _unread


def _round(directory, owner, selector, *, selected=None, expected=None):
    issue = selector["issue"]
    comments = []
    endpoint = ENDPOINT.replace("/52/", f"/{issue}/")

    def capture(page, deadline):
        rows, link = _page(page, deadline, endpoint)
        if isinstance(rows, list):
            comments.extend(rows)
        return rows, link

    before = inspect_team(directory, **selector)
    if before["error_code"]:
        return "cache_error"
    _before(owner, issue, before)
    refreshed = inspect_team(directory, **selector, live=True, reader=capture)
    if refreshed["error_code"]:
        return refreshed["error_code"]
    cached = inspect_team(directory, **selector)
    if cached["error_code"]:
        return "cache_error"
    _commit(owner, issue, cached, refreshed)
    with _store(owner, issue) as db:
        unread = _unread(db, cached)
    snapshot = triage(directory, **selector)
    if snapshot["source"] != "cache":
        return "cache_error"
    new = {
        (item["comment_id"], item["updated_at"])
        for item in refreshed["candidates"]
        if item["change"] == "new"
    }
    eligible = []
    for item in cached["candidates"]:
        key = (item["comment_id"], item["updated_at"])
        data = evaluate_snapshot(
            snapshot, comments, selector["account"], issue, key[0], selector["worker_id"]
        )
        if "brief" in data:
            eligible.append((key, data["brief"]))
        else:
            print(item["task_id"], data["reason"])
    for item in refreshed["candidates"]:
        if item["change"] == "withdrawn":
            print(item["task_id"], "撤回或不再可见")
    if len(eligible) != 1:
        print("多个首项待人工核对。" if eligible else "没有符合条件的新首项。")
        return None
    key, brief = eligible[0]
    if (expected is None and key not in new) or (*key, 0) not in unread:
        print("旧版本、编辑或重复通知，不再提示。")
        return None
    if triage(directory, **selector) != snapshot:
        return "snapshot_changed"
    if expected is not None:
        if (key, brief) != expected:
            return "snapshot_changed"
        selected.append(expected)
        return None
    path = owner / f"intake-{issue}.sqlite3"
    if path.is_symlink():
        return "cache_error"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS shown(id INTEGER, updated TEXT, PRIMARY KEY(id,updated))"
        )
        inserted = db.execute("INSERT OR IGNORE INTO shown VALUES (?,?)", key).rowcount
    if inserted and selected is not None:
        selected.append((key, brief))
    elif inserted:
        print(
            "{repository} · {worker} · #{issue} · {task} · 版本 {version}\n{url}\n{requirement}".format(
                **brief
            ),
            flush=True,
        )
    else:
        print("重复版本，已提示。")
    return None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, required=True)
    parser.add_argument("--account", required=True)
    parser.add_argument("--worker-id")
    parser.add_argument("--issue", type=int, required=True)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--rounds", type=int, choices=(1, 2, 3), default=1)
    parser.add_argument("--interval", type=int, default=MIN_INTERVAL)
    args = parser.parse_args(argv)
    selector = {"account": args.account, "worker_id": args.worker_id, "issue": args.issue}
    if not valid_scope(**selector) or args.interval < MIN_INTERVAL:
        parser.error("身份范围不符或间隔少于 120 秒")
    if not args.live:
        print("离线模式无法核对新派单与最新回执。")
        return 1
    try:
        owner, _ = _scope(args.cache_dir, args.account, [args.issue], args.worker_id)
        with _exclusive(owner):
            for number in range(1, args.rounds + 1):
                print(f"检查第 {number}/{args.rounds} 轮", flush=True)
                error = _round(args.cache_dir, owner, selector)
                if error:
                    print(f"扫描或核对失败（{error}），状态未知。", flush=True)
                if error == "rate_limited":
                    return 1
                if number < args.rounds:
                    time.sleep(args.interval)
        return int(bool(error))
    except KeyboardInterrupt:
        print("已中断检查。")
        return 130
    except (WatchError, sqlite3.Error, OSError, OverflowError):
        print("检查实例忙或缓存不可用。")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
