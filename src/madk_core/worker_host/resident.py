"""User-session polling only. No path to an executor or remote writes."""

import json
import os
import socket
import sqlite3
import tempfile
import time
from contextlib import closing, contextmanager, nullcontext
from pathlib import Path
from types import SimpleNamespace

from .. import dispatch_watch, worker
from ..device import ReadExhausted, resilient_reads
from ..errors import MadkError, PolicyViolation
from . import claim
from .store import HostAlreadyRunning, identity_key

SCHEMA = """
CREATE TABLE IF NOT EXISTS history(seq INTEGER PRIMARY KEY, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS inbox(id TEXT PRIMARY KEY, body TEXT NOT NULL);
PRAGMA user_version=1;
"""


def _wait(interval):
    # A long sleep can continue after resume on platforms that stop monotonic time.
    wall, mono = time.time(), time.monotonic()
    previous = 0.0
    while True:
        elapsed = time.monotonic() - mono
        delta = time.time() - wall
        if abs(delta - elapsed) > 10 or elapsed - previous > 15:
            return True
        if elapsed >= interval:
            return False
        previous = elapsed
        time.sleep(min(5, interval - elapsed))


@contextmanager
def _exclusive(root):
    with closing(sqlite3.connect(root / "owner.sqlite3", timeout=0)) as lock:
        try:
            lock.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode == sqlite3.SQLITE_BUSY:
                raise PolicyViolation("Resident already running") from None
            raise
        yield


def _record(db, row):
    with db:
        db.execute("INSERT INTO history(body) VALUES(?)", (json.dumps(row),))
        db.execute("DELETE FROM history WHERE seq <= (SELECT MAX(seq)-256 FROM history)")


def _inbox(db, result):
    if result["role"] != "leader" or result["truncated"]:
        raise PolicyViolation("Invalid or incomplete notification batch")
    # Persist before the cursor advances. Replaying after a crash is idempotent.
    with db:
        for notice in result["notifications"]:
            db.execute(
                "INSERT OR IGNORE INTO inbox VALUES(?,?)",
                (dispatch_watch._digest(notice), json.dumps(notice)),
            )


def _poll(args, db):
    adapter = worker.GitHubProjectAdapter(
        worker.GhClient(background=True), args.project_repository
    )
    secret = worker.device_secret(adapter, args.device)
    if args.command == "worker":
        return claim.inspect_once(
            adapter,
            secret,
            SimpleNamespace(claim=not args.probe, device=args.device, state_dir=args.state_dir),
        )
    captured = {}

    def emit(result):
        _inbox(db, result)
        captured.update(result)

    dispatch_watch.poll_once(
        adapter, secret, args.state_dir / "notifications", emit, device=args.device, limit=50
    )
    return {
        "status": "watching",
        "revision": captured["revision"],
        "received": len(captured["notifications"]),
    }


def _status(root):
    with closing(
        sqlite3.connect((root / "state.sqlite3").resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        rows = [
            json.loads(row[0])
            for row in db.execute("SELECT body FROM history ORDER BY seq DESC LIMIT 8")
        ]
        notices = [
            json.loads(row[0])
            for row in db.execute("SELECT body FROM inbox ORDER BY rowid DESC LIMIT 10")
        ]
    if not rows:
        raise PolicyViolation("No resident heartbeat")
    with closing(sqlite3.connect(root / "owner.sqlite3", timeout=0)) as lock:
        try:
            lock.execute("BEGIN IMMEDIATE")
            running = False
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode != sqlite3.SQLITE_BUSY:
                raise
            running = True
    age = time.time() - rows[0]["utc"]
    stale = not running or age < 0 or age > rows[0]["interval"] + 180
    print(
        json.dumps(
            {
                "running": running,
                "stale": stale,
                "latest": rows[0],
                "previous": rows[1:],
                "recent_notifications": notices,
            }
        )
    )
    return 0 if not stale else 2


def _root(args):
    return (
        args.state_dir
        / "resident"
        / identity_key(args.command, args.project_repository.casefold(), args.device)
    )


@contextmanager
def _offline():
    # Reserve a local TCP port without listening. Only this CLI and its child gh see the proxy.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        proxy = f"http://127.0.0.1:{sock.getsockname()[1]}"
        keys = ("HTTPS_PROXY", "https_proxy", "NO_PROXY", "no_proxy")
        old = {key: os.environ.get(key) for key in keys}
        try:
            for key in keys:
                os.environ[key] = "" if key.lower() == "no_proxy" else proxy
            yield
        finally:
            for key, value in old.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


def _loop(args):
    root = _root(args)
    if args.status:
        return _status(root)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with _exclusive(root), closing(sqlite3.connect(root / "state.sqlite3")) as db:
        if db.execute("PRAGMA user_version").fetchone()[0] not in (0, 1):
            raise PolicyViolation("Unsupported resident schema")
        db.executescript(SCHEMA)
        last = db.execute("SELECT body FROM history ORDER BY seq DESC LIMIT 1").fetchone()
        success = json.loads(last[0])["last_success"] if last else None
        start = time.time()
        count = 0
        gap = False
        while True:
            count += 1
            row = {
                "schema_version": "1.0",
                "role": args.command,
                "pid": os.getpid(),
                "started": start,
                "interval": args.interval,
                "cycle": count,
                "clock_gap": gap,
                "execution_authorized": False,
            }
            if count == 1:
                _record(db, dict(row, status="starting", utc=start, last_success=success))
            try:
                with _offline() if args.probe and count == 1 else nullcontext():
                    result = _poll(args, db)
                success = time.time()
            except ReadExhausted:
                result = {"status": "offline"}
            except tuple(claim._TRANSIENT):
                result = {"status": "publishing"}
            except HostAlreadyRunning:
                result = {"status": "busy"}
            except (MadkError, ValueError, OSError, sqlite3.Error) as exc:
                result = {"status": "blocked", "reason": type(exc).__name__}
            row.update(result, utc=time.time(), last_success=success)
            _record(db, row)
            if args.once or args.probe:
                print(json.dumps(row), flush=True)
                if args.probe and count == 1:
                    if row["status"] != "offline":
                        raise PolicyViolation("Expected isolated offline read")
                    continue
                return 0 if row["status"] not in ("offline", "blocked", "publishing", "busy") else 2
            gap = _wait(args.interval)


@resilient_reads()
def run(args):
    if not 60 <= args.interval <= 3600:
        raise PolicyViolation("Use 60–3600 seconds")
    try:
        if not args.probe:
            return _loop(args)
        # Never touch the live cursor or take a claim during a connectivity probe.
        with tempfile.TemporaryDirectory() as tmp:
            args.state_dir = Path(tmp)
            return _loop(args)
    except KeyboardInterrupt:
        return 130
    except (sqlite3.Error, OSError) as exc:
        raise PolicyViolation(f"Resident storage unavailable ({type(exc).__name__})") from None
