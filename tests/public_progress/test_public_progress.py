"""Offline fixtures only. Subprocesses never contact GitHub."""

import json
import os
import socket
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from threading import Event
from unittest.mock import Mock

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from madk_core import public_progress as cache
from madk_core.public_progress import github, progress
from madk_core.public_progress.__main__ import main

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((ROOT / "schemas/public-progress/snapshot.schema.json").read_text())
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=FormatChecker())
STAMP = "2026-01-01T00:00:00Z"
ISSUE = {
    "number": 4,
    "title": "合成任务",
    "state": "open",
    "updated_at": STAMP,
    "body": "private-body",
    "user": {"login": "private-profile"},
    "comments_url": "private-url",
}
PSEUDO = ISSUE | {"number": 7, "title": "模拟变更", "pull_request": {}}
PULL = PSEUDO | {"head": {"sha": "a" * 40, "user": "private-profile"}}


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Unexpected network")

    monkeypatch.setattr(github.http.client, "HTTPSConnection", forbidden)


def page(rows, link=None, status=200, headers=None):
    response = Mock(status=status, length=0)
    response.getheader.side_effect = ({"Link": link} | (headers or {})).get
    response.read.return_value = json.dumps(rows).encode()
    return response


def mock_http(monkeypatch, *responses):
    conn = Mock()
    conn.getresponse.side_effect = list(responses)
    factory = Mock(return_value=conn)
    monkeypatch.setattr(github.http.client, "HTTPSConnection", factory)
    return factory, conn


def next_link(resource, number=2):
    return f'<https://api.github.com/repos/{github.REPO}/{resource}?state=open&sort=created&direction=asc&per_page=100&page={number}>; rel="next"'


def seed(root, monkeypatch):
    mock_http(monkeypatch, page([ISSUE, PSEUDO]), page([PULL]))
    result = progress(root, live=True)
    VALIDATOR.validate(result)
    assert result["status"] == "fresh"
    return result


def test_pagination_redaction_and_cli(tmp_path, monkeypatch, capsys):
    Draft202012Validator.check_schema(SCHEMA)
    factory, conn = mock_http(
        monkeypatch,
        page([ISSUE], next_link("issues")),
        page([ISSUE, PSEUDO]),
        page([PULL], next_link("pulls")),
        page([PULL]),
    )
    args = ["progress", "--cache-dir", str(tmp_path)]
    monkeypatch.setattr(sys, "argv", args)
    assert main() == 1
    empty = json.loads(capsys.readouterr().out)
    VALIDATOR.validate(empty)
    assert empty["status"] == "unknown" and empty["issue_count"] is None
    with pytest.raises(SystemExit):
        monkeypatch.setattr(sys, "argv", args + ["--li"])
        main()
    factory.assert_not_called()
    monkeypatch.setattr(sys, "argv", args + ["--live"])
    assert main() == 0
    result = json.loads(capsys.readouterr().out)
    VALIDATOR.validate(result)
    assert result["issue_count"] == result["pr_count"] == 1
    assert result["issues"][0]["number"] == 4
    assert result["pull_requests"][0]["head_sha"] == "a" * 40
    assert result == progress(tmp_path)
    assert factory.call_count == conn.request.call_count == 4
    for call, request, (resource, number) in zip(
        factory.call_args_list,
        conn.request.call_args_list,
        [("issues", 1), ("issues", 2), ("pulls", 1), ("pulls", 2)],
        strict=True,
    ):
        assert call.args == ("api.github.com",)
        assert request.args == (
            "GET",
            f"/repos/{github.REPO}/{resource}?state=open&sort=created&direction=asc&per_page=100&page={number}",
        )
        assert set(request.kwargs) == {"headers"}
        assert set(request.kwargs["headers"]) == {"Accept", "User-Agent"}
    assert "private-" not in json.dumps(result)
    for path in tmp_path.iterdir():
        assert b"private-" not in path.read_bytes()


@pytest.mark.parametrize(
    "failure,code",
    [
        (socket.gaierror("private-marker"), "dns_error"),
        (TimeoutError("private-marker"), "timeout"),
        (ConnectionError("private-marker"), "network_error"),
        (page([], status=429), "rate_limited"),
        (page([], status=403, headers={"X-RateLimit-Remaining": "0"}), "rate_limited"),
        (page([], status=302, headers={"Location": "https://example.org"}), "http_error"),
        (page({"body": "private-marker"}), "invalid_response"),
        (page([ISSUE], next_link("issues", 1)), "bad_pagination"),
        (page([ISSUE], '<https://example.org/>; rel="next"'), "bad_pagination"),
        (page([ISSUE | {"title": "changed"}]), "inconsistent_pages"),
    ],
)
def test_partial_failure_keeps_complete_snapshot(tmp_path, monkeypatch, failure, code):
    old = seed(tmp_path, monkeypatch)
    factory, _ = mock_http(monkeypatch, page([ISSUE], next_link("issues")), failure)
    failed = progress(tmp_path, live=True)
    VALIDATOR.validate(failed)
    assert factory.call_count == 2
    assert failed["error_code"] == code and not failed["complete"] and failed["stale"]
    assert failed["status"] == "stale" and "private-marker" not in json.dumps(failed)
    assert progress(tmp_path) == failed
    for key in ("issues", "pull_requests", "observed_at", "issue_count", "pr_count"):
        assert failed[key] == old[key]


def test_first_failure_is_unknown_then_empty_is_valid(tmp_path, monkeypatch):
    mock_http(monkeypatch, page([PSEUDO]), page([]))
    unknown = progress(tmp_path, live=True)
    VALIDATOR.validate(unknown)
    assert unknown["status"] == "unknown" and unknown["pull_requests"] is None
    mock_http(monkeypatch, page([]), page([]))
    result = progress(tmp_path, live=True)
    VALIDATOR.validate(result)
    assert result["complete"] and result["issues"] == result["pull_requests"] == []
    instant = datetime.fromisoformat(result["observed_at"])
    monkeypatch.setattr(cache, "_utc", lambda: instant + timedelta(minutes=5))
    expired = progress(tmp_path)
    VALIDATOR.validate(expired)
    assert expired["complete"] and expired["stale"]


def test_writer_exclusion_and_consistent_read(tmp_path, monkeypatch):
    old = seed(tmp_path, monkeypatch)
    acquired, release = Event(), Event()

    def wait():
        acquired.set()
        assert release.wait(10)
        return [], []

    monkeypatch.setattr(cache, "fetch", wait)
    with ThreadPoolExecutor(max_workers=1) as pool:
        writer = pool.submit(progress, tmp_path, live=True)
        try:
            assert acquired.wait(5)
            reader = progress(tmp_path)
            assert reader["stale"] and reader["issues"] == old["issues"]
            other = progress(tmp_path, live=True)
            assert other["error_code"] == "busy" and other["stale"]
        finally:
            release.set()
        assert writer.result()["issue_count"] == 0


def test_process_killed_during_publish(tmp_path, monkeypatch):
    old = seed(tmp_path, monkeypatch)
    program = """
from madk_core import public_progress as cache
from pathlib import Path
import os, sys
cache.fetch=lambda: ([],[])
def die(db,*args):
    db.execute("BEGIN IMMEDIATE")
    db.execute("DELETE FROM items")
    os._exit(73)
cache._replace=die
cache.progress(Path(sys.argv[1]),live=True)
"""
    result = subprocess.run(
        [sys.executable, "-c", program, str(tmp_path)],
        timeout=20,
        check=False,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
    )
    assert result.returncode == 73
    recovered = progress(tmp_path)
    VALIDATOR.validate(recovered)
    assert recovered["error_code"] == "unconfirmed" and recovered["stale"]
    assert (
        recovered["issues"] == old["issues"] and recovered["pull_requests"] == old["pull_requests"]
    )
    assert seed(tmp_path, monkeypatch)["complete"]


def test_new_pr_between_collections_never_replaces_known_snapshot(tmp_path, monkeypatch):
    old = seed(tmp_path, monkeypatch)
    mock_http(monkeypatch, page([ISSUE]), page([PULL]))
    inconsistent = progress(tmp_path, live=True)
    assert inconsistent["status"] == "stale"
    assert inconsistent["error_code"] == "inconsistent_pages"
    assert inconsistent["observed_at"] == old["observed_at"]
    mock_http(monkeypatch, page([ISSUE]), page([]))
    recovered = progress(tmp_path, live=True)
    assert recovered["status"] == "fresh"
    assert recovered["issue_count"] == 1 and recovered["pr_count"] == 0


def test_truncated_pr_pages_or_invalid_head_preserve_prior(tmp_path, monkeypatch):
    old = seed(tmp_path, monkeypatch)
    for last in (page([]), page([PULL | {"head": {"sha": "short"}}]), TimeoutError()):
        mock_http(monkeypatch, page([ISSUE, PSEUDO]), page([PULL], next_link("pulls")), last)
        failed = progress(tmp_path, live=True)
        VALIDATOR.validate(failed)
        assert failed["stale"] and failed["pull_requests"] == old["pull_requests"]
        assert failed["observed_at"] == old["observed_at"]


def test_progress_fixture_and_cache_read_without_network(tmp_path, monkeypatch):
    example = json.loads((ROOT / "docs/public-progress/example.json").read_text(encoding="utf-8"))
    VALIDATOR.validate(example)
    assert example["stale"] and not example["complete"]
    cached = seed(tmp_path, monkeypatch)
    monkeypatch.setattr(cache, "fetch", lambda: pytest.fail("unexpected fetch"))
    assert progress(tmp_path) == cached


def test_timeout_during_pull_fetch_without_prior_cache(tmp_path, monkeypatch):
    mock_http(monkeypatch, page([ISSUE, PSEUDO]), TimeoutError("private-marker"))
    result = progress(tmp_path, live=True)
    assert result["status"] == "unknown" and result["error_code"] == "timeout"
    assert result["issues"] is None and result["pull_requests"] is None
    assert progress(tmp_path) == result
    assert all(b"private-" not in path.read_bytes() for path in tmp_path.iterdir())
