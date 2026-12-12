"""No live requests, redirect following, proxy or account configuration."""

import json
from pathlib import Path
from unittest.mock import Mock

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from madk_core.sync_host import public
from madk_core.sync_host.store import control, health

REPO = "weiyuzzz/multi-agent-development-kit"
INFO = {"full_name": REPO, "private": False, "updated_at": "2026-01-01T04:00:00+02:00"}


def stub(monkeypatch, status=200, body=INFO):
    connection = Mock()
    response = connection.getresponse.return_value
    response.status = status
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
    assert failed["status"] == "unavailable"
    assert failed["last_successful_sync_at"] == result["last_successful_sync_at"]
    assert failed["repository_updated_at"] == result["repository_updated_at"]
    assert "sensitive-marker" not in json.dumps(failed)
    assert public.metadata(tmp_path) == failed
    control(tmp_path, "offline")
    paused = public.metadata(tmp_path, check=True)
    assert paused["status"] == "offline"
    assert paused["last_successful_sync_at"] == result["last_successful_sync_at"]
    assert factory.call_count == 2
    control(tmp_path, "online")
    assert baseline == health(tmp_path)
    assert not (tmp_path / "registry").exists()
    schema = Path(__file__).resolve().parents[2] / "schemas/sync-host/public-metadata.schema.json"
    for item in (result, failed, paused):
        Draft202012Validator(
            json.loads(schema.read_text()), format_checker=FormatChecker()
        ).validate(item)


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
    assert factory.call_count == connection.request.call_count == 1
