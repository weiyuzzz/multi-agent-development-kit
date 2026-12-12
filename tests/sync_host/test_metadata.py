"""No live requests, redirect following, proxy or account configuration."""

import http.client
import json
import socket
import sqlite3
import ssl
import sys
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from madk_core.sync_host import public
from madk_core.sync_host.store import control, health

REPO = "weiyuzzz/multi-agent-development-kit"
INFO = {"full_name": REPO, "private": False, "updated_at": "2026-01-01T04:00:00+02:00"}


SCHEMA = Path(__file__).resolve().parents[2] / "schemas/sync-host/public-metadata.schema.json"
VALIDATOR = Draft202012Validator(json.loads(SCHEMA.read_text()), format_checker=FormatChecker())


def stub(monkeypatch, status=200, body=INFO):
    connection = Mock()
    response = connection.getresponse.return_value
    response.status = status
    response.getheader.return_value = None
    response.read.return_value = json.dumps(body).encode()
    factory = Mock(return_value=connection)
    monkeypatch.setattr(public.http.client, "HTTPSConnection", factory)
    return factory, connection


def test_anonymous_fixed_destination_and_failure_keeps_receipt(tmp_path, monkeypatch):
    factory, connection = stub(monkeypatch)
    control(tmp_path, "online")
    baseline = health(tmp_path)
    assert public.metadata(tmp_path)["status"] == "unchecked"
    factory.assert_not_called()
    result = public.metadata(tmp_path, check=True)
    factory.assert_called_once_with("api.github.com", timeout=8)
    connection.request.assert_called_once_with(
        "GET",
        "/repos/" + REPO,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "madk-sync-host"},
    )
    connection.close.assert_called_once()
    assert result["repository_updated_at"] == "2026-01-01T02:00:00Z"
    assert result["status"] == "reachable"
    assert result["last_checked_at"] == result["last_successful_sync_at"]
    connection.request.side_effect = TimeoutError("sensitive-marker")
    failed = public.metadata(tmp_path, check=True)
    assert failed["error_code"] == "timeout"
    assert failed["status"] == "unavailable"
    assert failed["last_successful_sync_at"] == result["last_successful_sync_at"]
    assert failed["repository_updated_at"] == result["repository_updated_at"]
    assert "sensitive-marker" not in json.dumps(failed)
    assert public.metadata(tmp_path) == failed
    control(tmp_path, "offline")
    paused = public.metadata(tmp_path, check=True)
    assert paused["error_code"] is None
    assert paused["status"] == "offline"
    assert paused["last_successful_sync_at"] == result["last_successful_sync_at"]
    assert factory.call_count == 2
    control(tmp_path, "online")
    assert baseline == health(tmp_path)
    assert not (tmp_path / "registry").exists()
    for item in (result, failed, paused):
        VALIDATOR.validate(item)


@pytest.mark.parametrize(
    "status,body",
    [
        (301, INFO),
        (403, INFO),
        (503, INFO),
        (200, INFO | {"private": True}),
        (200, INFO | {"full_name": "another/project"}),
        (200, INFO | {"updated_at": "invalid"}),
        (200, {}),
    ],
)
def test_no_redirect_or_false_success(tmp_path, monkeypatch, status, body):
    factory, connection = stub(monkeypatch, status, body)
    result = public.metadata(tmp_path, check=True)
    assert result["status"] == "unavailable"
    assert result["last_successful_sync_at"] is None
    assert result["repository_updated_at"] is None
    assert result["error_code"] == ("invalid_response" if status == 200 else "http_error")
    assert factory.call_count == connection.request.call_count == 1


@pytest.mark.parametrize(
    "failure,code",
    [
        (socket.gaierror(socket.EAI_AGAIN, "private-marker"), "dns_error"),
        (socket.herror("private-marker"), "dns_error"),
        (TimeoutError("private-marker"), "timeout"),
        (ssl.SSLCertVerificationError("private-marker"), "tls_error"),
        (ssl.SSLError("private-marker"), "tls_error"),
        (ConnectionResetError("private-marker"), "network_error"),
        (http.client.IncompleteRead(b"private-marker"), "invalid_response"),
    ],
)
def test_cli_failure_diagnostics_and_restart(tmp_path, monkeypatch, capsys, failure, code):
    from madk_core.sync_host.__main__ import main

    factory, connection = stub(monkeypatch)
    success = public.metadata(tmp_path, check=True)
    connection.getresponse.side_effect = failure
    argv = ["sync_host", "--state-dir", str(tmp_path), "github-check"]
    monkeypatch.setattr(sys, "argv", argv)
    assert main() == 1
    output = capsys.readouterr()
    assert not output.err and "private-marker" not in output.out
    failed = json.loads(output.out)
    VALIDATOR.validate(failed)
    assert failed["status"] == "unavailable" and failed["error_code"] == code
    assert failed["last_successful_sync_at"] == success["last_successful_sync_at"]
    assert failed["repository_updated_at"] == success["repository_updated_at"]
    argv[-1] = "github-status"
    assert main() == 0
    assert json.loads(capsys.readouterr().out) == failed
    assert factory.call_count == connection.request.call_count == 2
    assert b"private-marker" not in (tmp_path / "public-metadata/metadata.db").read_bytes()
    connection.getresponse.side_effect = None
    recovered = public.metadata(tmp_path, check=True)
    assert recovered["status"] == "reachable" and recovered["error_code"] is None
    assert recovered["last_successful_sync_at"] == recovered["last_checked_at"]


@pytest.mark.parametrize(
    "status,headers,code",
    [
        (429, {}, "rate_limited"),
        (403, {"X-RateLimit-Remaining": "0"}, "rate_limited"),
        (403, {"Retry-After": "60"}, "rate_limited"),
        (403, {"X-RateLimit-Remaining": "1"}, "http_error"),
        (403, {}, "http_error"),
        (302, {"Location": "private-marker"}, "http_error"),
        (503, {"Retry-After": "60"}, "http_error"),
    ],
)
def test_http_classification_without_body_or_redirect(tmp_path, monkeypatch, status, headers, code):
    factory, connection = stub(monkeypatch)
    previous = public.metadata(tmp_path, check=True)
    response = connection.getresponse.return_value
    response.status = status
    response.getheader.side_effect = headers.get
    response.read.reset_mock()
    result = public.metadata(tmp_path, check=True)
    VALIDATOR.validate(result)
    response.read.assert_not_called()
    assert result["error_code"] == code and result["status"] == "unavailable"
    assert result["last_successful_sync_at"] == previous["last_successful_sync_at"]
    assert "private-marker" not in json.dumps(result)
    assert factory.call_count == connection.request.call_count == 2


@pytest.mark.parametrize("raw", [b"private-marker", b"x" * 131073, b"null", b"{}", b"\xff"])
def test_invalid_body(tmp_path, monkeypatch, raw):
    _, connection = stub(monkeypatch)
    connection.getresponse.return_value.read.return_value = raw
    result = public.metadata(tmp_path, check=True)
    VALIDATOR.validate(result)
    assert result["error_code"] == "invalid_response"
    assert result["last_successful_sync_at"] is None
    assert "private-marker" not in json.dumps(result)


def test_r2_metadata_upgrade(tmp_path, monkeypatch):
    directory = tmp_path / "public-metadata"
    directory.mkdir()
    previous = "2026-01-01T00:00:00Z"
    with closing(sqlite3.connect(directory / "metadata.db")) as db, db:
        db.execute("""CREATE TABLE metadata(
            id INTEGER PRIMARY KEY CHECK(id=1), status TEXT DEFAULT 'unchecked',
            checked TEXT, updated TEXT, synced TEXT)""")
        db.execute("INSERT INTO metadata VALUES(1,'unavailable',?,?,?)", (previous,) * 3)
    factory, _ = stub(monkeypatch, 429)
    old = public.metadata(tmp_path)
    factory.assert_not_called()
    VALIDATOR.validate(old)
    assert old["status"] == "unavailable" and old["error_code"] is None
    assert old["last_successful_sync_at"] == previous
    failed = public.metadata(tmp_path, check=True)
    assert failed["error_code"] == "rate_limited"
    assert failed["last_successful_sync_at"] == previous
    assert failed["repository_updated_at"] == previous
