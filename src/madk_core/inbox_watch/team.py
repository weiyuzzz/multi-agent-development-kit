"""Bounded reminders over the team inbox's public, scoped interface."""

import sqlite3
import time
from contextlib import closing, contextmanager, nullcontext

from madk_core.assignment_inbox import InboxError
from madk_core.assignment_inbox.identity import scope
from madk_core.assignment_inbox.reconcile import decisions
from madk_core.assignment_inbox.team import ACCOUNTS, ISSUES, inspect_team

from . import COMMENT_URL, MIN_INTERVAL, WatchError, _exclusive

APP_ID = 0x4D415457
CHANGES = {"new": "新增", "edited": "编辑", "withdrawn": "撤回或不再可见", "cached": "缓存候选"}


def _scope(directory, account, issues, worker_id=None):
    if account not in ACCOUNTS or not issues or any(type(i) is not int for i in issues):
        raise WatchError("账号或 Issue 超出团队提醒范围。")
    if len(set(issues)) != len(issues):
        raise WatchError("同一个 Issue 只能选择一次。")
    try:
        for issue in issues:
            scoped = scope(directory, account, issue, worker_id, ISSUES)
    except InboxError as exc:
        raise WatchError("Worker 身份或范围需人工核实。") from exc
    root = scoped / "team-watch-v1"
    owner = root / account
    if root.is_symlink() or owner.is_symlink():
        raise WatchError("团队提醒路径无效。")
    return owner, scoped


@contextmanager
def _store(owner, issue, write=False):
    path = owner / f"issue-{issue}.sqlite3"
    if path.is_symlink():
        raise WatchError("团队提醒记录路径无效。")
    if not write and not path.exists():
        yield None
        return
    uri = path.absolute().as_uri() + ("?mode=rwc" if write else "?mode=ro")
    with closing(sqlite3.connect(uri, uri=True)) as db, db:
        if write:
            db.execute("BEGIN IMMEDIATE")
        version = (
            db.execute("PRAGMA application_id").fetchone()[0],
            db.execute("PRAGMA user_version").fetchone()[0],
        )
        if version == (0, 0) and not db.execute("SELECT 1 FROM sqlite_master").fetchone():
            if not write:
                yield None
                return
            db.execute(
                "CREATE TABLE notice (id INTEGER, updated TEXT, withdrawn INTEGER, "
                "task TEXT, stage TEXT, change TEXT, read INTEGER DEFAULT 0, "
                "PRIMARY KEY (id, updated, withdrawn))"
            )
            db.execute(
                "CREATE TABLE current (id INTEGER PRIMARY KEY, updated TEXT, task TEXT, stage TEXT)"
            )
            db.execute(f"PRAGMA application_id={APP_ID}")
            db.execute("PRAGMA user_version=1")
        elif version != (APP_ID, 1):
            raise WatchError("团队提醒记录格式无效。")
        yield db


def _current(result):
    return {
        item["comment_id"]: (item["updated_at"], item["task_id"], item["stage"])
        for item in result["candidates"]
    }


def _remember(db, key, task, stage, change):
    db.execute(
        "INSERT INTO notice (id, updated, withdrawn, task, stage, change) VALUES (?, ?, ?, ?, ?, ?) "
        "ON CONFLICT (id, updated, withdrawn) DO UPDATE SET change=excluded.change "
        "WHERE notice.change='cached'",
        (*key, task, stage, change),
    )


def _before(owner, issue, cached):
    with _store(owner, issue, write=True) as db:
        for comment_id, (updated, task, stage) in _current(cached).items():
            _remember(db, (comment_id, updated, 0), task, stage, "cached")
            db.execute(
                "INSERT OR IGNORE INTO current VALUES (?, ?, ?, ?)",
                (comment_id, updated, task, stage),
            )


def _commit(owner, issue, cached, refreshed):
    fresh = {}
    with _store(owner, issue, write=True) as db:
        for item in refreshed["candidates"]:
            change = item["change"]
            key = (item["comment_id"], item["updated_at"], int(change == "withdrawn"))
            fresh[key] = (item["task_id"], item["stage"], change)
        if cached["status"] == "offline":
            # The successful live round confirms the latest cache. A durable
            # prior snapshot also recovers a withdrawal missed at a crash.
            visible = _current(cached)
            previous = {row[0]: row[1:] for row in db.execute("SELECT * FROM current")}
            changed_ids = {key[0] for key in fresh}
            for comment_id, (updated, task, stage) in previous.items():
                if comment_id in changed_ids:
                    continue
                current = visible.get(comment_id)
                if current is None:
                    fresh[(comment_id, updated, 1)] = (task, stage, "withdrawn")
                elif current != (updated, task, stage):
                    updated, task, stage = current
                    fresh[(comment_id, updated, 0)] = (task, stage, "edited")
            for comment_id, (updated, task, stage) in visible.items():
                if comment_id not in previous and comment_id not in changed_ids:
                    fresh[(comment_id, updated, 0)] = (task, stage, "new")
            db.execute("DELETE FROM current")
            db.executemany(
                "INSERT INTO current VALUES (?, ?, ?, ?)",
                ((key, *values) for key, values in visible.items()),
            )
        for key, fields in fresh.items():
            _remember(db, key, *fields)
    return fresh.keys()


def _unread(db, cached):
    pending = {
        (key, updated, 0): (task, stage, "cached")
        for key, (updated, task, stage) in _current(cached).items()
    }
    if db is not None:
        for comment_id, updated, withdrawn, task, stage, change, read in db.execute(
            "SELECT * FROM notice"
        ):
            key = (comment_id, updated, withdrawn)
            if read:
                pending.pop(key, None)
            else:
                pending[key] = (task, stage, change)
    return pending


def _url(issue, comment_id):
    return COMMENT_URL.replace("/52#", f"/{issue}#") + str(comment_id)


def _show(owner, issue, cached, fresh, emitted, relations, failed):
    with _store(owner, issue) as db:
        pending = _unread(db, cached)
    for task, pair in relations.items():
        if pair and not failed:
            old, _ = pair
            pending.pop((*old, 0), None)
    unread = pending.keys() - emitted
    for key in sorted(unread):
        comment_id, updated, _ = key
        task, stage, change = pending[key]
        source = "本轮发现" if key in fresh else "缓存（历史观察）"
        suffix = ""
        pair = relations.get(task)
        if failed or key[2] or (task in relations and not pair):
            suffix += " · 待核对"
        elif pair and key[:2] == pair[1]:
            suffix += f" · 已替代预留 {pair[0][0]}"
        elif pair:
            suffix += " · 历史版本待核对"
        label = "预留" if stage == "reserved" else "首项候选"
        print(
            f"{source} · {CHANGES[change]} · {label}{suffix} · {task} · {_url(issue, comment_id)} · {updated}",
            flush=True,
        )
    emitted.update(unread)
    if not unread:
        print(f"Issue #{issue} 没有新增显示的未读提醒。", flush=True)


def acknowledge_team(directory, account, issue, version, *, worker_id=None):
    owner, _ = _scope(directory, account, (issue,), worker_id)
    selector = {"worker_id": worker_id} if worker_id else {}
    with _exclusive(owner):
        cached = inspect_team(directory, account=account, **selector, issue=issue)
        with _store(owner, issue, write=True) as db:
            matching = {
                key: fields for key, fields in _unread(db, cached).items() if key[:2] == version
            }
            if not matching:
                raise WatchError("该 Issue 中找不到指定版本的未读提醒。")
            for key, fields in matching.items():
                _remember(db, key, *fields)
                db.execute("UPDATE notice SET read=1 WHERE id=? AND updated=? AND withdrawn=?", key)
    print(f"已在本地标记已读 · {_url(issue, version[0])} · {version[1]}", flush=True)


def watch_team(
    directory, account, issues, *, worker_id=None, live=False, rounds=1, interval=MIN_INTERVAL
):
    owner, scoped = _scope(directory, account, issues, worker_id)
    if type(rounds) is not int or not 1 <= rounds <= 3 or interval < MIN_INTERVAL:
        raise WatchError("在线检查限 1–3 轮，间隔至少 120 秒。")

    selector = {"worker_id": worker_id} if worker_id else {}
    emitted = {issue: set() for issue in issues}
    with _exclusive(owner) if live else nullcontext():
        for number in range(1, (rounds if live else 1) + 1):
            unknown = False
            if live:
                print(f"检查第 {number}/{rounds} 轮 · {account}", flush=True)
            for issue in issues:
                cached = inspect_team(directory, account=account, **selector, issue=issue)
                fresh = ()
                error = None
                if live:
                    _before(owner, issue, cached)
                    result = inspect_team(
                        directory, account=account, **selector, issue=issue, live=True
                    )
                    error = result["error_code"]
                    if not error:
                        cached = inspect_team(directory, account=account, **selector, issue=issue)
                        fresh = _commit(owner, issue, cached, result)
                if error or cached["error_code"]:
                    unknown = True
                    print(
                        f"Issue #{issue} 状态未知（{error or cached['error_code']}）。", flush=True
                    )
                relations = decisions(scoped, account, issue)
                _show(
                    owner,
                    issue,
                    cached,
                    fresh,
                    emitted[issue],
                    relations,
                    error or cached["error_code"],
                )
                if error == "rate_limited":
                    print("GitHub 限流，已停止全部团队检查。", flush=True)
                    return 1
            if live and number < rounds:
                time.sleep(interval)
    return int(unknown)
