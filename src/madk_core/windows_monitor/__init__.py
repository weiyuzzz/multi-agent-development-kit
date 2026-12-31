"""User-level foreground control. No PID lookup or process termination."""

import sqlite3
import time
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

from ..progress_watch import watch
from ..public_progress.snapshot import read_snapshot

LOCK = "monitor-lock.db"
CONTROL = "monitor-control.db"


class StopRequested(Exception):
    pass


@contextmanager
def _lock(root):
    with closing(sqlite3.connect(root / LOCK, timeout=0)) as db:
        try:
            db.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode != sqlite3.SQLITE_BUSY:
                raise
            yield False
        else:
            yield True


def _control(root, create=False):
    uri = (root / CONTROL).resolve().as_uri()
    new = create and not (root / CONTROL).exists()
    db = sqlite3.connect(uri + ("?mode=rwc" if create else "?mode=rw"), uri=True, timeout=1)
    try:
        if new and not db.execute("SELECT 1 FROM sqlite_master").fetchone():
            db.execute("CREATE TABLE madk_monitor_v1(id INTEGER PRIMARY KEY, run TEXT, stop INT)")
        if db.execute("SELECT type,name FROM sqlite_master").fetchall() != [
            ("table", "madk_monitor_v1")
        ]:
            raise ValueError
        return db
    except BaseException:
        db.close()
        raise


def report(row):
    def value(key):
        return "未知" if row.get(key) is None else row[key]

    state = {"fresh": "近期", "stale": "过期", "unknown": "未知"}[row["status"]]
    print(
        f"轮次 {row.get('cycle', '—')} · 缓存{state} · 最后成功时间 {value('observed_at')} · "
        f"Issue {value('issue_count')} · PR {value('pr_count')}",
        flush=True,
    )
    error = row["error_code"]
    if error:
        advice = {
            "busy": "目录忙，请等待当前同步结束。",
            "rate_limited": "已限流，请稍后手动重试。",
            "interrupted": "操作中断，请查询缓存后再启动。",
            "cache_error": "检查目录权限及缓存完整性，保留原件并换新目录重试。",
            "unconfirmed": "同步尚未确认，请稍后查询。",
        }.get(error, "检查网络和公开库可用性，稍后重试。")
        print(f"原因 {error} · {advice}", flush=True)
    elif state != "近期":
        print("如需更新，请手动使用 start --live。", flush=True)


def inspect(root, stop=False):
    if not (root / LOCK).exists() and not (root / CONTROL).exists():
        print("本入口未启动。")
        return int(stop)
    # Read the generation BEFORE probing the lock. A delayed command cannot stop a successor.
    with closing(_control(root)) as db:
        row = db.execute("SELECT run, stop FROM madk_monitor_v1 WHERE id=1").fetchone()
        if not (root / LOCK).is_file():
            raise ValueError
        with _lock(root) as free:
            if free:
                print("未运行。" if not row else "上次异常退出，可重新启动。")
                return int(stop)
        if not row or len(row[0]) != 32:
            raise ValueError
        if stop:
            with db:
                changed = db.execute(
                    "UPDATE madk_monitor_v1 SET stop=1 WHERE id=1 AND run=?", (row[0],)
                ).rowcount
                if not changed:
                    raise ValueError
        print("已请求停止，请等待当前轮结束并查询确认。" if stop or row[1] else "前台同步运行中。")
        return 0


def run(root: Path, action, live, cycles, interval):
    if any(p.is_symlink() for p in (root, root / LOCK, root / CONTROL)):
        raise ValueError
    if action != "start" or not live:
        code = inspect(root, action == "stop")
        snapshot = read_snapshot(root)
        report(snapshot)
        return code or int(bool(snapshot["error_code"]) and action != "stop")
    root.mkdir(parents=True, exist_ok=True)
    with _lock(root) as free:
        if not free:
            print("目录忙，请先查询已有实例。")
            return 1
        with closing(_control(root, True)) as db:
            generation = uuid.uuid4().hex
            with db:
                db.execute("INSERT OR REPLACE INTO madk_monitor_v1 VALUES(1,?,0)", (generation,))

            def check():
                row = db.execute("SELECT run,stop FROM madk_monitor_v1 WHERE id=1").fetchone()
                if row != (generation, 0):
                    if row == (generation, 1):
                        raise StopRequested
                    raise ValueError

            def wait(seconds):
                end = time.monotonic() + seconds
                while True:
                    check()
                    remaining = end - time.monotonic()
                    if remaining <= 0:
                        return
                    time.sleep(min(0.25, remaining))

            try:
                check()
                return watch(
                    root, live=True, cycles=cycles, interval=interval, wait=wait, emit=report
                )
            except StopRequested:
                print("前台同步已停止。")
                return 0
            finally:
                with db:
                    db.execute("DELETE FROM madk_monitor_v1 WHERE run=?", (generation,))
