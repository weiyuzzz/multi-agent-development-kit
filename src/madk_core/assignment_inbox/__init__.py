"""Offline-first candidate inbox for the fixed Worker and public issue."""

import hashlib
import http.client
import json
import re
import sqlite3
import time
from collections import OrderedDict
from contextlib import closing
from datetime import datetime
from pathlib import Path
from threading import Lock
from urllib.parse import parse_qs, urlsplit

HOST = "api.github.com"
ENDPOINT = "/repos/weiyuzzz/multi-agent-development-kit/issues/52/comments"
CANONICAL = "/repositories/1491972936/issues/52/comments"
APP_ID = 0x4D41494E
PAGE_SIZE = 100
MAX_PAGES = 5
MAX_BYTES = 1024 * 1024
LEADER_ID = 108586793
HEADER = re.compile(
    r"### Leader 派单 · (MADK-52-R[1-9][0-9]*) · (首项执行|Reserved 预留) · [1-9][0-9]* 点"
)
WORKER = re.compile(r"指定 Mac @JohnBrown-31243，Refs #52。(?!.*Worker ID)")
TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")


class InboxError(Exception):
    pass


# Only anonymous, public single-page responses. Retain no comments on disk.
# Multi-page results need fresh Link headers, even when a page body is unchanged.
_pages = OrderedDict()
_lock = Lock()


def _page(page, deadline, endpoint=ENDPOINT):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise InboxError("timeout")
    key = (endpoint, PAGE_SIZE, page)
    with _lock:
        saved = _pages.get(key)
    with closing(http.client.HTTPSConnection(HOST, timeout=min(8, remaining))) as connection:
        connection.request(
            "GET",
            f"{endpoint}?per_page={PAGE_SIZE}&page={page}",
            headers={
                **({"If-None-Match": saved[0]} if saved else {}),
                "Accept": "application/vnd.github+json",
                "User-Agent": "madk-assignment-inbox",
            },
        )
        response = connection.getresponse()
        if response.status == 304 and saved:
            if response.getheader("Link") or time.monotonic() >= deadline:
                with _lock:
                    _pages.pop(key, None)
                raise InboxError("unstable_pagination")
            return json.loads(saved[1]), None
        if response.status == 429 or (
            response.status == 403
            and (
                response.getheader("Retry-After")
                or response.getheader("X-RateLimit-Remaining") == "0"
            )
        ):
            raise InboxError("rate_limited")
        if 300 <= response.status < 400:
            raise InboxError("redirect")
        if response.status != 200:
            raise InboxError("http_error")
        raw = bytearray()
        while True:
            if time.monotonic() >= deadline:
                raise InboxError("timeout")
            chunk = response.read1(min(65536, MAX_BYTES + 1 - len(raw)))
            if not chunk:
                break
            raw.extend(chunk)
            if len(raw) > MAX_BYTES:
                raise InboxError("response_too_large")
        if response.length:
            raise InboxError("incomplete_page")
        rows, link = json.loads(raw), response.getheader("Link")
        tag = response.getheader("ETag")
        with _lock:
            _pages.pop(key, None)
            if (page == 1 and not link and isinstance(rows, list) and len(rows) < PAGE_SIZE
                    and isinstance(tag, str) and re.fullmatch(r'(?:W/)?"[!-~]{1,128}"', tag)):
                _pages[key] = (tag, bytes(raw))
                if len(_pages) > 8:
                    _pages.popitem(last=False)
        return rows, link


def _next(link, page, endpoint=ENDPOINT, canonical=CANONICAL):
    relations = {}
    for part in link.split(",") if link else ():
        match = re.fullmatch(r'\s*<([^<>]+)>\s*;\s*rel="(next|prev|first|last)"\s*', part)
        if not match or match[2] in relations:
            raise InboxError("invalid_pagination")
        url = urlsplit(match[1])
        params = parse_qs(url.query, strict_parsing=True)
        if (
            url.scheme != "https"
            or url.netloc != HOST
            or url.fragment
            or url.path not in (endpoint, canonical)
            or set(params) != {"per_page", "page"}
            or params["per_page"] != [str(PAGE_SIZE)]
            or len(params["page"]) != 1
            or not re.fullmatch(r"[1-9][0-9]{0,5}", params["page"][0])
        ):
            raise InboxError("invalid_pagination")
        relations[match[2]] = int(params["page"][0])
    if "next" in relations and relations["next"] != page + 1:
        raise InboxError("invalid_pagination")
    if relations.get("last", page) > page and "next" not in relations:
        raise InboxError("incomplete_page")
    return "next" in relations


def _positive(value):
    return type(value) is int and 0 < value < 2**63


def _comment(item, header=HEADER, worker_pattern=WORKER):
    if not isinstance(item, dict) or not _positive(item.get("id")):
        raise InboxError("malformed_comment")
    updated, user, body = item.get("updated_at"), item.get("user"), item.get("body")
    if (
        not isinstance(updated, str)
        or not TIMESTAMP.fullmatch(updated)
        or not isinstance(body, str)
        or user is not None
        and (
            not isinstance(user, dict)
            or not _positive(user.get("id"))
            or not isinstance(user.get("login"), str)
        )
    ):
        raise InboxError("malformed_comment")
    datetime.fromisoformat(updated)
    author = user["id"] if user else 0
    login = user["login"] if user else ""
    digest = hashlib.sha256(json.dumps([login, body], ensure_ascii=True).encode()).hexdigest()
    lines = body.splitlines()
    heading = header.fullmatch(lines[0]) if lines else None
    worker = len(lines) > 1 and worker_pattern.match(lines[1])
    task, stage = None, None
    if author == LEADER_ID and login == "weiyuzzz" and heading and worker:
        task = heading[1]
        stage = "reserved" if heading[2] == "Reserved 预留" else "candidate"
    return item["id"], author, updated, digest, task, stage


def _collect(
    reader, endpoint=ENDPOINT, canonical=CANONICAL, header=HEADER, worker=WORKER, *, stable=False
):
    deadline = time.monotonic() + 24
    seen = {}
    prior_pages = set()
    for page in range(1, MAX_PAGES + 1):
        rows, link = reader(page, deadline)
        if not isinstance(rows, list) or len(rows) > PAGE_SIZE:
            raise InboxError("malformed_page")
        more = _next(link, page, endpoint, canonical)
        if (page > 1 and not rows) or (more and len(rows) != PAGE_SIZE):
            raise InboxError("incomplete_page")
        for raw in rows:
            row = _comment(raw, header, worker)
            if stable and row[0] in prior_pages:
                raise InboxError("unstable_pagination")
            if seen.setdefault(row[0], row) != row:
                raise InboxError("conflicting_page")
        prior_pages.update(seen)
        if not more:
            if len(rows) == PAGE_SIZE:
                raise InboxError("incomplete_page")
            return seen.values()
    raise InboxError("page_limit")


def _candidate(row):
    return {"comment_id": row[0], "updated_at": row[2], "task_id": row[4], "stage": row[5]}


def _apply(db, rows):
    output = []
    for row in rows:
        current = db.execute("SELECT * FROM seen WHERE id=?", (row[0],)).fetchone()
        if current:
            if current[1] not in (0, row[1]) and row[1] != 0:
                raise InboxError("author_conflict")
            if row[2] < current[2] or row == current:
                continue
            if current[2] == row[2]:
                raise InboxError("version_conflict")
        db.execute("INSERT OR REPLACE INTO seen VALUES (?,?,?,?,?,?)", row)
        if row[4]:
            output.append(_candidate(row))
    return sorted(output, key=lambda value: value["comment_id"])


def _run(cache_dir, live, reader):
    path = Path(cache_dir) / "inbox.sqlite3"
    if path.is_symlink() or path.parent.is_symlink():
        raise InboxError("cache_error")
    if not live:
        if not path.exists():
            return []
        with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)) as db:
            if db.execute("PRAGMA application_id").fetchone() != (APP_ID,) or db.execute(
                "PRAGMA user_version"
            ).fetchone() != (1,):
                raise InboxError("cache_error")
            return [
                _candidate(row)
                for row in db.execute("SELECT * FROM seen WHERE task IS NOT NULL ORDER BY id")
            ]
    rows = _collect(reader)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        app = db.execute("PRAGMA application_id").fetchone()[0]
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if app == version == 0 and not db.execute("SELECT 1 FROM sqlite_master").fetchone():
            db.execute(
                "CREATE TABLE seen(id INTEGER PRIMARY KEY, author INTEGER, updated TEXT, digest TEXT, task TEXT, stage TEXT)"
            )
            db.execute(f"PRAGMA application_id={APP_ID}")
            db.execute("PRAGMA user_version=1")
        elif (app, version) != (APP_ID, 1):
            raise InboxError("cache_error")
        return _apply(db, rows)


def inspect(cache_dir, *, live=False, reader=_page):
    status, candidates, error = ("refreshed" if live else "offline"), [], None
    try:
        candidates = _run(cache_dir, live, reader)
    except InboxError as exc:
        error = str(exc)
    except TimeoutError:
        error = "timeout"
    except sqlite3.Error:
        error = "cache_error"
    except (OSError, http.client.HTTPException):
        error = "io_error"
    except (ValueError, UnicodeError, RecursionError):
        error = "malformed_response"
    return {
        "schema_version": "1.0",
        "status": "unknown" if error else status,
        "error_code": error,
        "candidates": candidates,
    }
