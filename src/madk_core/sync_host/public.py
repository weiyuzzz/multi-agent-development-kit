"""Explicit anonymous metadata check. No configurable URL, auth, redirect or event sink."""

import http.client
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime

from .store import exclusive, health, now

REPOSITORY = "weiyuzzz/multi-agent-development-kit"


def _request():
    with closing(http.client.HTTPSConnection("api.github.com", timeout=8)) as connection:
        connection.request(
            "GET",
            "/repos/" + REPOSITORY,
            headers={"Accept": "application/vnd.github+json", "User-Agent": "madk-sync-host"},
        )
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError("Unexpected HTTP response")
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


def metadata(root, *, check=False):
    """Keep the latest check separate from the last successful metadata receipt."""
    directory = root / "public-metadata"
    directory.mkdir(parents=True, exist_ok=True)
    with exclusive(directory), closing(sqlite3.connect(directory / "metadata.db")) as db:
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS metadata(
                id INTEGER PRIMARY KEY CHECK(id=1), status TEXT DEFAULT 'unchecked',
                checked TEXT, updated TEXT, synced TEXT)""")
            db.execute("INSERT OR IGNORE INTO metadata(id) VALUES(1)")
        if check:
            status = "offline"
            updated = None
            if not health(root)["offline"]:
                try:
                    updated = _request()
                    status = "reachable"
                except (
                    OSError,
                    http.client.HTTPException,
                    ValueError,
                    TypeError,
                    KeyError,
                    OverflowError,
                    RecursionError,
                ):
                    status = "unavailable"
            checked = now()
            with db:
                db.execute(
                    """UPDATE metadata SET status=?, checked=?,
                    updated=coalesce(?,updated), synced=coalesce(?,synced)""",
                    (status, checked, updated, checked if updated else None),
                )
        status, checked, updated, synced = db.execute(
            "SELECT status,checked,updated,synced FROM metadata"
        ).fetchone()
        return {
            "schema_version": "1.0",
            "source": "github_public_metadata",
            "repository": REPOSITORY,
            "status": status,
            "last_checked_at": checked,
            "repository_updated_at": updated,
            "last_successful_sync_at": synced,
        }
