"""Explicit anonymous metadata check. No configurable URL, auth, redirect or event sink."""

import http.client
import json
import socket
import sqlite3
import ssl
from contextlib import closing
from datetime import UTC, datetime

from .store import exclusive, health, now

REPOSITORY = "weiyuzzz/multi-agent-development-kit"


class _HTTPFailure(Exception):
    def __init__(self, limited):
        self.code = "rate_limited" if limited else "http_error"
        super().__init__(self.code)


def _request():
    with closing(http.client.HTTPSConnection("api.github.com", timeout=8)) as connection:
        connection.request(
            "GET",
            "/repos/" + REPOSITORY,
            headers={"Accept": "application/vnd.github+json", "User-Agent": "madk-sync-host"},
        )
        response = connection.getresponse()
        if response.status != 200:
            limited = response.status == 429 or (
                response.status == 403
                and (
                    response.getheader("X-RateLimit-Remaining") == "0"
                    or bool(response.getheader("Retry-After"))
                )
            )
            raise _HTTPFailure(limited)
        limit = 128 * 1024
        raw = response.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("Oversized response")
        data = json.loads(raw)
        if (
            not isinstance(data, dict)
            or data.get("full_name") != REPOSITORY
            or data.get("private") is not False
        ):
            raise ValueError("Unexpected repository")
        updated = datetime.fromisoformat(data["updated_at"])
        if updated.utcoffset() is None:
            raise ValueError("Missing UTC offset")
        return updated.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _check():
    """Only fixed diagnostics may cross the transport boundary."""
    try:
        return _request(), None
    except _HTTPFailure as error:
        return None, error.code
    except (socket.gaierror, socket.herror):
        return None, "dns_error"
    except TimeoutError:
        return None, "timeout"
    except ssl.SSLError:
        return None, "tls_error"
    except OSError:
        return None, "network_error"
    except (
        http.client.HTTPException,
        ValueError,
        TypeError,
        KeyError,
        OverflowError,
        RecursionError,
    ):
        return None, "invalid_response"


def metadata(root, *, check=False):
    """Keep the latest check separate from the last successful metadata receipt."""
    directory = root / "public-metadata"
    directory.mkdir(parents=True, exist_ok=True)
    with exclusive(directory), closing(sqlite3.connect(directory / "metadata.db")) as db:
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS metadata(
                id INTEGER PRIMARY KEY CHECK(id=1), status TEXT DEFAULT 'unchecked',
                checked TEXT, updated TEXT, synced TEXT)""")
            # R2 had no diagnostics. Preserve its successful receipt during migration.
            if "error_code" not in {row[1] for row in db.execute("PRAGMA table_info(metadata)")}:
                db.execute("ALTER TABLE metadata ADD COLUMN error_code TEXT")
            db.execute("INSERT OR IGNORE INTO metadata(id) VALUES(1)")
        if check:
            status = "offline"
            updated = None
            error_code = None
            if not health(root)["offline"]:
                updated, error_code = _check()
                status = "unavailable" if error_code else "reachable"
            checked = now()
            with db:
                db.execute(
                    """UPDATE metadata SET status=?, checked=?, error_code=?,
                    updated=coalesce(?,updated), synced=coalesce(?,synced)""",
                    (status, checked, error_code, updated, checked if updated else None),
                )
        status, checked, updated, synced, error_code = db.execute(
            "SELECT status,checked,updated,synced,error_code FROM metadata"
        ).fetchone()
        return {
            "schema_version": "1.0",
            "source": "github_public_metadata",
            "repository": REPOSITORY,
            "status": status,
            "error_code": error_code,
            "last_checked_at": checked,
            "repository_updated_at": updated,
            "last_successful_sync_at": synced,
        }
