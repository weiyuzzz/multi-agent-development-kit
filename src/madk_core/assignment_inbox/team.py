"""Explicit, isolated notification scopes for the supervised Worker pilot."""

import http.client
import re
import sqlite3
from contextlib import closing
from functools import partial
from pathlib import Path

from . import APP_ID, CANONICAL, ENDPOINT, LEADER_ID, InboxError, _candidate, _collect, _page
from .identity import CLOUD, SHARED, scope

ACCOUNTS = {
    "JohnBrown-31243": "Mac",
    "zephyrlin72-source": "Windows",
    "weiyuzzz": "云 Codex",
}
ISSUES = (26, 27, 28, 48, 52)
PROJECT = "weiyuzzz--multi-agent-development-kit"
VERSION = 2


def _changes(db, rows):
    previous = {row[0]: row for row in db.execute("SELECT * FROM seen")}
    changes = []
    for row in rows:
        saved = previous.pop(row[0], None)
        old = saved[:6] if saved else None
        if old:
            if old[1] not in (0, row[1]) and row[1] != 0:
                raise InboxError("author_conflict")
            if row[2] < old[2]:
                continue
            if row[2] == old[2] and row != old:
                raise InboxError("version_conflict")
        was_candidate = bool(saved and saved[6] and old[4])
        db.execute("INSERT OR REPLACE INTO seen VALUES (?,?,?,?,?,?,1)", row)
        if row[4] and (not was_candidate or row != old):
            changes.append(dict(_candidate(row), change="edited" if was_candidate else "new"))
        elif was_candidate and not row[4]:
            changes.append(dict(_candidate(row[:4] + old[4:]), change="withdrawn"))
    for old in previous.values():
        if old[6]:
            db.execute("UPDATE seen SET visible=0 WHERE id=?", (old[0],))
            if old[4]:
                changes.append(dict(_candidate(old), change="withdrawn"))
    return sorted(changes, key=lambda value: value["comment_id"])


def _run(path, live, collect, references):
    for entry in (path, path.parent, *list(path.parents)[1:3]):
        if entry.is_symlink():
            raise InboxError("cache_error")
    if not live and not path.exists():
        return []
    if live:
        path.parent.mkdir(parents=True, exist_ok=True)
        uri = path.absolute().as_uri()
    else:
        uri = path.absolute().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db, db:
        # Hold the write lock across collection so an older concurrent scan
        # cannot infer withdrawal from a snapshot fetched before a newer scan.
        if live:
            db.execute("BEGIN IMMEDIATE")
        app = db.execute("PRAGMA application_id").fetchone()[0]
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if app == version == 0 and not db.execute("SELECT 1 FROM sqlite_master").fetchone():
            if not live:
                return []
            db.execute(
                "CREATE TABLE seen(id INTEGER PRIMARY KEY, author INTEGER, updated TEXT, "
                "digest TEXT, task TEXT, stage TEXT, visible INTEGER NOT NULL)"
            )
            db.execute(f"PRAGMA application_id={APP_ID}")
            db.execute(f"PRAGMA user_version={VERSION}")
        elif (app, version) != (APP_ID, VERSION):
            raise InboxError("cache_error")
        if live:
            from .reconcile import record

            rows = list(collect())
            record(db, rows, references)
            return _changes(db, rows)
        return [
            dict(_candidate(row), change="cached")
            for row in db.execute(
                "SELECT * FROM seen WHERE visible=1 AND task IS NOT NULL ORDER BY id"
            )
        ]


def inspect_team(cache_dir, *, account, issue, live=False, reader=None, worker_id=None):
    """Inspect one explicit scope. The injected reader is for offline tests."""
    status = "refreshed" if live else "offline"
    result = {
        "schema_version": "2.0",
        "account": account,
        "issue": issue,
        "status": status,
        "error_code": None,
        "candidates": [],
    }
    try:
        if account not in ACCOUNTS or type(issue) is not int:
            raise InboxError("invalid_scope")
        cache_dir = scope(cache_dir, account, issue, worker_id, ISSUES)
        if worker_id:
            result.update(schema_version="3.0", worker_id=worker_id)
        endpoint = ENDPOINT.replace("/52/", f"/{issue}/")
        canonical = CANONICAL.replace("/52/", f"/{issue}/")
        header = re.compile(
            rf"### Leader 派单 · (MADK-{issue}-R[1-9][0-9]*(?:-F[1-9][0-9]*)?)"
            r" · (首项执行|Reserved 预留) · [1-9][0-9]* 点"
        )
        worker = re.compile(rf"指定 {ACCOUNTS[account]} @{re.escape(account)}，Refs #{issue}。")
        if worker_id == CLOUD:
            worker = re.compile(
                r"指定 云 Codex 2 @JohnBrown-31243，Refs #53。Worker ID cloud-codex-02。"
            )
        from .reconcile import reference

        references = {}
        fetch = reader or partial(_page, endpoint=endpoint)

        def capture(page, deadline):
            items, link = fetch(page, deadline)
            if isinstance(items, list):
                for item in items:
                    if (
                        isinstance(item, dict)
                        and type(item.get("id")) is int
                        and isinstance(item.get("body"), str)
                    ):
                        lines = item["body"].splitlines()
                        if (
                            account == SHARED
                            and len(lines) > 1
                            and header.fullmatch(lines[0])
                            and isinstance(item.get("user"), dict)
                            and item["user"].get("id") == LEADER_ID
                            and item["user"].get("login") == "weiyuzzz"
                            and f"@{SHARED}，Refs #{issue}。" in lines[1]
                            and lines[1].startswith("指定 ")
                        ):
                            match = worker.match(lines[1])
                            if not match or "Worker ID" in lines[1][match.end() :]:
                                raise InboxError("identity_needs_review")
                        references[item["id"]] = reference(item["body"])
            return items, link

        collect = partial(
            _collect,
            capture,
            endpoint,
            canonical,
            header,
            worker,
            stable=True,
        )
        path = Path(cache_dir) / PROJECT / account / str(issue) / "inbox.sqlite3"
        result["candidates"] = _run(path, live, collect, references)
    except InboxError as exc:
        result["error_code"] = str(exc)
    except TimeoutError:
        result["error_code"] = "timeout"
    except sqlite3.Error:
        result["error_code"] = "cache_error"
    except (OSError, http.client.HTTPException):
        result["error_code"] = "io_error"
    except (ValueError, UnicodeError, RecursionError):
        result["error_code"] = "malformed_response"
    if result["error_code"]:
        result["status"] = "unknown"
    return result
