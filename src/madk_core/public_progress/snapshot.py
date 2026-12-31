"""Read the #81 snapshot without entering its cache initialization path."""

import re
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from madk_core import public_progress as cache

_ERRORS = frozenset(
    [
        "invalid_request",
        "rate_limited",
        "http_error",
        "incomplete_response",
        "bad_pagination",
        "inconsistent_pages",
        "dns_error",
        "timeout",
        "tls_error",
        "network_error",
        "invalid_response",
        "busy",
        "unconfirmed",
        "cache_error",
    ]
)


def _timestamp(value):
    if not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z", value
    ):
        raise ValueError
    datetime.fromisoformat(value)


def read_snapshot(root: Path):
    path = root / "progress.db"
    try:
        if root.is_symlink() or path.is_symlink() or (root / "writer.db").is_symlink():
            raise ValueError
        if not path.exists():
            return cache._response()
        if not path.is_file():
            raise ValueError
        with closing(
            sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True, timeout=1)
        ) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            if db.execute("PRAGMA application_id").fetchone() != (
                cache._APPLICATION,
            ) or db.execute("PRAGMA user_version").fetchone() != (1,):
                raise ValueError
            result = cache._read(db, None)
        if result["error_code"] is not None and result["error_code"] not in _ERRORS:
            raise ValueError
        for key in ("observed_at", "last_attempt_at"):
            if result[key] is not None:
                _timestamp(result[key])
        for key in ("issues", "pull_requests"):
            for row in result[key] or ():
                _timestamp(row["updated_at"])
                if (
                    type(row["number"]) is not int
                    or row["number"] <= 0
                    or type(row["title"]) is not str
                    or not row["title"].strip()
                    or (
                        key == "pull_requests" and not re.fullmatch("[a-f0-9]{40}", row["head_sha"])
                    )
                ):
                    raise ValueError
        return result
    except (OSError, sqlite3.Error, ValueError, TypeError, OverflowError):
        return cache._response(error="cache_error")
