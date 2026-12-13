"""Bounded, offline-first reminders for the existing GitHub assignment inbox."""

import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path

from madk_core.assignment_inbox import inspect

COMMENT_URL = "https://github.com/weiyuzzz/multi-agent-development-kit/issues/52#issuecomment-"
APP_ID = 0x4D415757
MIN_INTERVAL = 120
STATE = "watch-notices.sqlite3"
LOCK = "watch-lock.sqlite3"


class WatchError(Exception):
    """A local error safe to display without including file or network details."""


@contextmanager
def _exclusive(directory):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / LOCK
    if path.is_symlink():
        raise WatchError("提醒锁路径无效。")
    with closing(sqlite3.connect(path, timeout=0)) as lock:
        try:
            lock.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise WatchError("已有提醒检查或本地确认正在运行。") from exc
            raise
        yield


@contextmanager
def _state(directory, write):
    path = directory / STATE
    if path.is_symlink():
        raise WatchError("提醒记录路径无效。")
    if not write and not path.exists():
        yield None
        return
    uri = path.absolute().as_uri() + ("?mode=rwc" if write else "?mode=ro")
    with closing(sqlite3.connect(uri, uri=True)) as db, db:
        if write:
            db.execute("BEGIN IMMEDIATE")
        app_id = db.execute("PRAGMA application_id").fetchone()[0]
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if app_id == version == 0 and not db.execute("SELECT 1 FROM sqlite_master").fetchone():
            if not write:
                # SQLite can leave an empty DB if first initialization is interrupted.
                yield None
                return
            db.execute(
                "CREATE TABLE notices (id INTEGER NOT NULL, updated TEXT NOT NULL, "
                "task TEXT NOT NULL, stage TEXT NOT NULL, acknowledged INTEGER NOT NULL DEFAULT 0, "
                "PRIMARY KEY (id, updated))"
            )
            db.execute(f"PRAGMA application_id={APP_ID}")
            db.execute("PRAGMA user_version=1")
        elif (app_id, version) != (APP_ID, 1):
            raise WatchError("提醒记录格式无效。")
        yield db


def _versions(result):
    return {
        (item["comment_id"], item["updated_at"]): (item["task_id"], item["stage"])
        for item in result["candidates"]
    }


def _pending(directory, cached, fresh=None, *, write=False):
    available = _versions(cached)
    if fresh is not None:
        available.update(_versions(fresh))
    with _state(directory, write) as db:
        if db is None:
            return available
        if write:
            db.executemany(
                "INSERT OR IGNORE INTO notices (id, updated, task, stage) VALUES (?, ?, ?, ?)",
                (key + values for key, values in available.items()),
            )
        for comment_id, updated, task, stage, acknowledged in db.execute(
            "SELECT id, updated, task, stage, acknowledged FROM notices"
        ):
            key = (comment_id, updated)
            if acknowledged:
                available.pop(key, None)
            else:
                available[key] = (task, stage)
    return available


def acknowledge(directory, version):
    directory = Path(directory)
    with _exclusive(directory):
        cache = inspect(directory)
        pending = _pending(directory, cache)
        if version not in pending:
            raise WatchError("找不到该版本的未读提醒，请核对评论 ID 和更新时间。")
        with _state(directory, True) as db:
            db.execute(
                "INSERT INTO notices VALUES (?, ?, ?, ?, 1) "
                "ON CONFLICT (id, updated) DO UPDATE SET acknowledged=1",
                version + pending[version],
            )
    print(f"已在本地标记已读 · {COMMENT_URL}{version[0]} · {version[1]}", flush=True)


def _show(pending, fresh, emitted):
    unread = pending.keys() - emitted
    for comment_id, updated in sorted(unread):
        key = (comment_id, updated)
        task, stage = pending[key]
        source = "本轮发现" if key in fresh else "缓存（历史观察）"
        label = "预留" if stage == "reserved" else "首项候选"
        print(f"{source} · {label} · {task} · {COMMENT_URL}{comment_id} · {updated}", flush=True)
        emitted.add(key)
    if not unread:
        print("没有新增显示的未读提醒。", flush=True)


def watch(directory, *, live=False, rounds=1, interval=MIN_INTERVAL):
    directory = Path(directory)
    if not live:
        cached = inspect(directory)
        if cached["status"] == "unknown":
            print(f"缓存状态未知（{cached['error_code']}）。", flush=True)
        _show(_pending(directory, cached), {}, set())
        return int(cached["status"] == "unknown")
    if type(rounds) is not int or not 1 <= rounds <= 3 or interval < MIN_INTERVAL:
        raise WatchError("在线检查限 1–3 轮，间隔至少 120 秒。")

    with _exclusive(directory):
        emitted = set()
        for number in range(1, rounds + 1):
            print(f"检查第 {number}/{rounds} 轮", flush=True)
            # Persist the prior cache before a refresh can replace a revision.
            _pending(directory, inspect(directory), write=True)
            result = inspect(directory, live=True)
            cached = inspect(directory)
            pending = _pending(directory, cached, result, write=True)
            if result["status"] == "unknown":
                print(f"在线状态未知（{result['error_code']}）。", flush=True)
            if cached["status"] == "unknown":
                print(f"缓存状态未知（{cached['error_code']}）。", flush=True)
            _show(pending, _versions(result), emitted)
            if result["error_code"] == "rate_limited":
                print("GitHub 限流，已停止检查。", flush=True)
                return 1
            if number < rounds:
                time.sleep(interval)
        return int(result["status"] == "unknown" or cached["status"] == "unknown")
