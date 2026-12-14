import json
import os
import socket
import subprocess
import sys
from contextlib import closing
from datetime import UTC, datetime, timedelta
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import Mock

import pytest

from madk_core.web_read_api import serve
from madk_core.web_read_api.__main__ import _handoff

API = "/v1/projects/madk/progress"
HTML = b'<script src="/assets/index-X.js"></script><link href="/assets/index-Y.css"><link href="/assets/mark-Z.svg">'


@pytest.fixture
def dist(tmp_path):
    root = tmp_path / "dist"
    assets = root / "assets"
    assets.mkdir(parents=True)
    (root / "index.html").write_bytes(HTML)
    for name in ("index-X.js", "index-Y.css", "mark-Z.svg"):
        (assets / name).write_bytes(b"fixture")
    (assets / "index-old.js").write_bytes(b"private-marker")
    (root / "hidden.txt").write_bytes(b"private-marker")
    return root


def read(server, path, token=None, headers=None, method="GET"):
    fields = {"Authorization": f"Bearer {token}"} if token else {}
    with closing(HTTPConnection("127.0.0.1", server.port, timeout=3)) as conn:
        conn.request(method, path, headers=fields | (headers or {}))
        res = conn.getresponse()
        assert res.getheader("Access-Control-Allow-Origin") is None
        assert res.getheader("Set-Cookie") is None
        assert res.getheader("Cache-Control") == "no-store"
        return res.status, res.getheader("Content-Type"), res.read()


def test_explicit_web_only(dist, tmp_path):
    with pytest.raises(ValueError), serve(web_dist=dist):
        pytest.fail("missing cache")
    with serve(cache_dir=tmp_path) as server:
        assert read(server, "/")[0] == 400
    with serve(cache_dir=tmp_path, web_dist=dist) as server:
        assert (
            read(server, "/")
            == read(server, "/index.html")
            == (200, "text/html; charset=utf-8", HTML)
        )
        for name, mime in [
            ("index-X.js", "text/javascript"),
            ("index-Y.css", "text/css"),
            ("mark-Z.svg", "image/svg+xml"),
        ]:
            assert read(server, "/assets/" + name) == (200, mime, b"fixture")
        assert read(server, "/", method="POST")[0] == 405
        (dist / "index.html").write_bytes(b"private-marker")
        assert read(server, "/")[2] == HTML
    with socket.socket() as sock:
        sock.settimeout(2)
        assert sock.connect_ex(("127.0.0.1", server.port)) != 0


def test_only_pinned_build_files(dist, tmp_path, capsys):
    with serve(cache_dir=tmp_path, web_dist=dist) as server:
        for path in [
            "/assets/",
            "/assets/index-old.js",
            "/assets/index-X.js.map",
            "/hidden.txt",
            "/../hidden.txt",
            "/%2e%2e/hidden.txt",
            "//index.html",
            "/index.html?private-marker",
            "/assets/../index.html",
            "http://example.invalid/",
            "/handoff",
            API + "?extra=private-marker",
        ]:
            status, _, body = read(server, path)
            assert status == 400
            assert b"private-marker" not in body
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize("name", ["index.html", "assets/index-X.js"])
@pytest.mark.parametrize("kind", ["hardlink", "symlink"])
def test_linked_files_rejected(dist, tmp_path, name, kind):
    other = tmp_path / "outside"
    other.write_bytes((dist / name).read_bytes())
    (dist / name).unlink()
    if kind == "hardlink":
        (dist / name).hardlink_to(other)
    else:
        try:
            (dist / name).symlink_to(other)
        except OSError as exc:
            if getattr(exc, "winerror", None) != 1314:
                raise
            pytest.skip("Windows symlink privilege unavailable (1314)")
    with pytest.raises(ValueError), serve(cache_dir=tmp_path, web_dist=dist):
        pytest.fail(kind)


@pytest.mark.parametrize(
    "header",
    [
        {"Origin": "null"},
        {"Origin": "http://localhost:1"},
        {"Referer": "https://example.invalid/"},
        {"Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "same-site"},
        {"Host": "other.invalid"},
        {"X-Role": "operator"},
        {"Cookie": "unexpected"},
    ],
)
def test_wrong_source(dist, tmp_path, header):
    with serve(cache_dir=tmp_path, web_dist=dist) as server:
        for path in ("/", API):
            assert read(server, path, server.grant("operator"), header)[0] == 400


def test_same_origin_no_cache_and_expiry(dist, tmp_path):
    now = [datetime(2026, 1, 1, tzinfo=UTC)]
    cache = tmp_path / "missing"
    with serve(cache_dir=cache, web_dist=dist, clock=lambda: now[0]) as server:
        origin = f"http://127.0.0.1:{server.port}"
        fields = {
            "Origin": origin,
            "Referer": origin + "/",
            "Sec-Fetch-Site": "same-origin",
            "Sec-Fetch-Mode": "cors",
        }
        assert read(server, API, headers=fields)[0] == 403
        assert read(server, API, server.grant("alice"), fields)[0] == 403
        token = server.grant("operator")
        status, _, body = read(server, API, token, fields)
        assert status == 200 and json.loads(body)["status"] == "unknown"
        server.revoke("operator")
        assert read(server, API, token, fields)[0] == 403
        token = server.grant("operator")
        now[0] += timedelta(seconds=60)
        assert read(server, API, token, fields)[0] == 403
    assert not cache.exists()


@pytest.mark.parametrize("redirect", ["stdin", "stdout", "stderr"])
def test_no_handoff_if_redirected(redirect, monkeypatch):
    demo = Mock()
    with monkeypatch.context() as patch:
        for name in ("stdin", "stdout", "stderr"):
            patch.setattr(sys, name, Mock(isatty=Mock(return_value=name != redirect)))
        assert _handoff(demo) is None
    demo.grant.assert_not_called()


def test_loopback_startup_without_resolver(monkeypatch, dist, tmp_path):
    def unexpected(*args):
        pytest.fail("loopback startup attempted name resolution")

    monkeypatch.setattr(socket, "getfqdn", unexpected)
    with serve(cache_dir=tmp_path, web_dist=dist) as server:
        assert server.port > 0


def test_scripted_input_cannot_grant(dist, tmp_path):
    root = Path(__file__).resolve().parents[2]
    cmd = [sys.executable, "-u", "-m", "madk_core.web_read_api", "--web-dist", dist]
    options = {
        "capture_output": True,
        "text": True,
        "timeout": 10,
        "env": {**os.environ, "PYTHONPATH": str(root / "src")},
    }
    assert subprocess.run(cmd, check=False, **options).returncode == 2
    try:
        result = subprocess.run(
            [*cmd, "--cache-dir", tmp_path],
            input=f"handoff\nget {API}\nquit\n",
            check=False,
            **options,
        )
    except subprocess.TimeoutExpired as exc:
        # TimeoutExpired carries raw bytes even in text mode. Never print them.
        out = exc.stdout or b""
        stage = "startup"
        for marker, following in (
            (b"> ", "pipe input"),
            (b"Interactive terminal required", "loopback GET"),
            (b"403", "quit/shutdown"),
        ):
            if marker in out:
                stage = following
        pytest.fail(f"CLI timed out during {stage}", pytrace=False)
    if result.returncode or result.stderr or "Operator (60s)" in result.stdout:
        pytest.fail("unexpected CLI exit or unsafe output", pytrace=False)
    assert "Interactive terminal required" in result.stdout
    assert "403" in result.stdout


def test_interactive_handoff_clears_display(monkeypatch):
    # Use a non-authorizing sentinel, never a grant from a live server.
    demo = Mock()
    demo.grant.return_value = "display-test"
    terminal = Mock()
    terminal.isatty.return_value = True
    terminal.fileno.return_value = 1
    with monkeypatch.context() as patch:
        for stream in ("stdin", "stdout", "stderr"):
            patch.setattr(sys, stream, terminal)
        patch.setattr("builtins.input", lambda prompt: "")
        assert _handoff(demo) == "display-test"
    demo.grant.assert_called_once_with("operator")
    writes = "".join(call.args[0] for call in terminal.write.call_args_list)
    assert writes.startswith("\033[?1049h")
    assert writes.count("display-test") == 1
    assert writes.endswith("\033[?1049l")
