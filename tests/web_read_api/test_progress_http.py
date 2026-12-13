import json
import socket
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta
from http.client import HTTPConnection
from pathlib import Path
from threading import Event

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from madk_core import public_progress as cache
from madk_core.web_read_api import serve

PATH = "/v1/projects/madk/progress"
ROOT = Path(__file__).resolve().parents[2]
SCHEMA = Draft202012Validator(
    json.loads((ROOT / "schemas/public-progress/snapshot.schema.json").read_text()),
    format_checker=FormatChecker(),
)


def get(server, token=None, path=PATH):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    with closing(HTTPConnection("127.0.0.1", server.port, timeout=4)) as conn:
        conn.request("GET", path, headers=headers)
        response = conn.getresponse()
        data = json.loads(response.read())
        if response.status == 200:
            SCHEMA.validate(data)
        else:
            assert response.status == 403
            assert data == {"schema_version": "1.0", "error": "forbidden"}
        return data


def rows(n):
    issue = {"number": n, "title": "synthetic", "updated_at": "2026-01-01T00:00:00Z"}
    return [issue], [dict(issue, number=n + 1, head_sha="a" * 40)]


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(cache, "fetch", lambda: pytest.fail("unexpected sync"))


def test_scope_and_expiration(tmp_path):
    now = [datetime(2026, 1, 1, tzinfo=UTC)]
    with serve() as disabled:
        assert get(disabled, disabled.grant("operator"))["error"] == "forbidden"
    with serve(cache_dir=tmp_path, clock=lambda: now[0]) as server:
        assert get(server)["error"] == "forbidden"
        for name in ("alice", "bob"):
            assert get(server, server.grant(name))["error"] == "forbidden"
        token = server.grant("operator")
        for path in (
            PATH + "/detail",
            PATH.replace("madk", "alpha"),
            PATH.replace("madk", "other"),
        ):
            assert get(server, token, path)["error"] == "forbidden"
        assert get(server, token)["status"] == "unknown"
        server.revoke("operator")
        assert get(server, token)["error"] == "forbidden"
        token = server.grant("operator")
        now[0] += timedelta(seconds=60)
        assert get(server, token)["error"] == "forbidden"
    assert not list(tmp_path.iterdir())
    with socket.socket() as sock:
        sock.settimeout(2)
        assert sock.connect_ex(("127.0.0.1", server.port)) != 0


@pytest.mark.parametrize("content", [b"", b"invalid-private-marker"])
def test_unreadable_cache_is_untouched(tmp_path, content):
    db = tmp_path / "progress.db"
    db.write_bytes(content)
    before = db.stat().st_mtime_ns
    with serve(cache_dir=tmp_path) as server:
        result = get(server, server.grant("operator"))
        assert result["status"] == "unknown" and result["error_code"] == "cache_error"
        assert "private-marker" not in str(result)
    assert db.read_bytes() == content and db.stat().st_mtime_ns == before
    assert list(tmp_path.iterdir()) == [db]


def test_original_snapshot_ages_without_sync(tmp_path, monkeypatch):
    now = [datetime(2026, 1, 1, tzinfo=UTC)]
    monkeypatch.setattr(cache, "_utc", lambda: now[0])
    with monkeypatch.context() as patch:
        patch.setattr(cache, "fetch", lambda: rows(1))
        expected = cache.progress(tmp_path, live=True)
    before = {f: f.stat().st_mtime_ns for f in tmp_path.iterdir()}
    with serve(cache_dir=tmp_path) as server:
        token = server.grant("operator")
        assert get(server, token) == expected
        now[0] += cache.MAX_AGE
        stale = get(server, token)
        assert stale == dict(expected, status="stale", stale=True)
    assert before == {f: f.stat().st_mtime_ns for f in tmp_path.iterdir()}


def test_while_refreshing(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "fetch", lambda: rows(1))
    cache.progress(tmp_path, live=True)
    entered, release = Event(), Event()

    def fetch():
        entered.set()
        assert release.wait(10)
        return rows(3)

    monkeypatch.setattr(cache, "fetch", fetch)
    with serve(cache_dir=tmp_path) as server, ThreadPoolExecutor(5) as pool:
        token = server.grant("operator")
        writer = pool.submit(cache.progress, tmp_path, live=True)
        try:
            assert entered.wait(5)
            for view in pool.map(lambda _: get(server, token), range(4)):
                assert view["status"] == "stale" and view["error_code"] == "unconfirmed"
                assert not view["complete"]
                assert view["issues"][0]["number"] == 1
                assert view["pull_requests"][0]["number"] == 2
        finally:
            release.set()
        updated = writer.result()
        assert get(server, token) == updated
        assert updated["issues"][0]["number"] == 3
