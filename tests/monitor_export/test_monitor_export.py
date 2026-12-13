import json
import socket
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from http.client import IncompleteRead
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from madk_core import monitor_export as exporter
from madk_core.web_read_api import serve

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = Draft202012Validator(
    json.loads((ROOT / "schemas/monitoring/response.schema.json").read_text()),
    format_checker=FormatChecker(),
)


@pytest.fixture
def ports(monkeypatch):
    seen = []

    @contextmanager
    def track():
        with serve() as demo:
            seen.append(demo.port)
            yield demo

    monkeypatch.setattr(exporter, "serve", track)
    yield seen
    for port in seen:
        with socket.socket() as sock:
            sock.settimeout(2)
            assert sock.connect_ex(("127.0.0.1", port)) != 0


@pytest.mark.parametrize("project", ["alpha", "beta"])
def test_real_http_export(project, tmp_path, ports, capsys):
    out = tmp_path / "workers.json"
    exporter.export(project, out)
    assert len(ports) == 1
    raw = out.read_bytes()
    assert len(raw) <= 2**20
    response = json.loads(raw.decode("utf8"))
    SCHEMA.validate(response)
    assert response["resource"] == "workers"
    assert response["project_id"] == project
    assert [w["agent_id"] for w in response["data"]] == [project + "-worker"]
    assert capsys.readouterr() == ("", "")
    assert list(tmp_path.iterdir()) == [out]


def test_expired_before_request(monkeypatch, tmp_path):
    now = [datetime(2026, 1, 1, tzinfo=UTC)]

    @contextmanager
    def expired():
        with serve(clock=lambda: now[0]) as demo:
            grant = demo.grant

            def issue(subject):
                token = grant(subject)
                now[0] += timedelta(seconds=60)
                return token

            demo.grant = issue
            yield demo

    monkeypatch.setattr(exporter, "serve", expired)
    with pytest.raises(ValueError, match="denied"):
        exporter.export("alpha", tmp_path / "snapshot.json")
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "bad", ["other", "mixed", "duplicate", "secret", "wrong_time", "array", "size", "key"]
)
def test_invalid_data_not_published(monkeypatch, tmp_path, bad):
    doc = json.loads(exporter._fetch("alpha"))
    if bad == "other":
        doc["project_id"] = "beta"
    elif bad == "mixed":
        doc["data"].append(dict(doc["data"][0], project_id="beta", agent_id="beta-worker"))
    elif bad == "duplicate":
        doc["data"] *= 2
    elif bad == "secret":
        doc["data"][0]["unexpected"] = "private-marker"
    elif bad == "wrong_time":
        doc["as_of"] = "invalid"
    elif bad == "array":
        doc = [doc]
    raw = json.dumps(doc).encode()
    if bad == "size":
        exporter._validate(raw.ljust(2**20), "alpha")
        raw = raw.ljust(2**20 + 1)
    if bad == "key":
        raw = b'{"resource":"summary",' + raw[1:]
    monkeypatch.setattr(exporter, "_fetch", lambda _: raw)
    with pytest.raises(ValueError):
        exporter.export("alpha", tmp_path / "output")
    assert not list(tmp_path.iterdir())


def test_existing_file_preserved_without_start(tmp_path, ports):
    out = tmp_path / "existing"
    out.write_bytes(b"unchanged")
    with pytest.raises(FileExistsError):
        exporter.export("alpha", out)
    assert out.read_bytes() == b"unchanged"
    with pytest.raises(ValueError):
        exporter.export("madk", tmp_path / "new")
    assert not ports


def test_racing_destination(tmp_path, monkeypatch, ports):
    out = tmp_path / "output"
    link = exporter.os.link

    def race(src, dst):
        out.write_bytes(b"other writer")
        link(src, dst)

    monkeypatch.setattr(exporter.os, "link", race)
    with pytest.raises(FileExistsError):
        exporter.export("alpha", out)
    assert out.read_bytes() == b"other writer"
    assert list(tmp_path.iterdir()) == [out]


def test_staging_failure(tmp_path, monkeypatch, ports):
    def interrupt(_):
        raise OSError("interrupted")

    monkeypatch.setattr(exporter.os, "fsync", interrupt)
    with pytest.raises(OSError):
        exporter.export("alpha", tmp_path / "output")
    assert not list(tmp_path.iterdir())


def test_interrupted_response(tmp_path, monkeypatch, ports):
    def interrupt(self):
        raise IncompleteRead(b"", 1)

    monkeypatch.setattr("http.client.HTTPResponse.read", interrupt)
    with pytest.raises(IncompleteRead):
        exporter.export("alpha", tmp_path / "output")
    assert len(ports) == 1
    assert not list(tmp_path.iterdir())
