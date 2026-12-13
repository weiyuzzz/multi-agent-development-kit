import json
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta
from http.client import HTTPConnection
from unittest.mock import Mock

import pytest

from madk_core.web_read_api import serve
from madk_core.web_read_api.__main__ import main
from madk_core.web_read_api.pairing import HEADER, PROGRESS

REQUEST = "/pair/request"
LOGOUT = "/pair/logout"


def call(demo, path=REQUEST, key=None, extra=None, method="POST"):
    headers = {"Sec-Fetch-Site": "same-origin", "Origin": f"http://127.0.0.1:{demo.port}"}
    if key is not None:
        headers[HEADER] = key
    with closing(HTTPConnection("127.0.0.1", demo.port, timeout=3)) as client:
        client.request(method, path, headers=headers | (extra or {}))
        response = client.getresponse()
        assert response.getheader("Cache-Control") == "no-store"
        assert not response.getheader("Access-Control-Allow-Origin")
        assert not response.getheader("Set-Cookie")
        body = response.read()
        if key and key.encode() in body:
            pytest.fail("session echoed", pytrace=False)
        return response.status, body


def read(demo, key, path=PROGRESS, extra=None):
    return call(demo, path, key, extra, "GET")[0]


@pytest.fixture
def demo(tmp_path):
    with serve(cache_dir=tmp_path, browser_session=True) as server:
        yield server


def request_pair(demo):
    assert demo.pairing.begin()
    status, body = call(demo)
    assert status == 200
    data = json.loads(body)
    return data["handle"], data["code"]


def test_default_and_required_cache(tmp_path):
    with serve(cache_dir=tmp_path) as demo:
        assert call(demo)[0] == 405
        assert call(demo, "/pair", method="GET")[0] == 400
        assert read(demo, "unused") == 400
    with pytest.raises(ValueError), serve(browser_session=True):
        pass


def test_scope_and_bearer_independence(demo, capsys):
    assert call(demo)[0] == 403
    bearer = {"Authorization": "Bearer " + demo.grant("operator")}
    key, code = request_pair(demo)
    assert call(demo)[0] == 403
    assert read(demo, key) == 403
    assert demo.pairing.confirm(code)
    assert not demo.pairing.confirm(code)
    assert read(demo, key) == 200
    assert read(demo, key, "/v1/projects/alpha/summary") == 400
    assert read(demo, key, extra=bearer) == 400
    assert read(demo, None, extra={"Authorization": "Bearer " + key}) == 403
    assert read(demo, None, extra=bearer) == 200
    assert call(demo, LOGOUT, "invalid")[0] == 403
    assert call(demo, LOGOUT, key)[0] == 200
    assert read(demo, key) == 403
    assert read(demo, None, extra=bearer) == 200
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize(
    "extra",
    [
        {"Origin": "null"},
        {"Origin": "http://127.0.0.1:1"},
        {"Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "none"},
        {"Referer": "https://example.invalid/"},
        {"Host": "localhost"},
        {"Cookie": "x=y"},
        {"Transfer-Encoding": "chunked"},
        {"Authorization": "Bearer invalid"},
        {"Content-Length": "1"},
    ],
)
def test_reject_foreign_or_ambiguous_headers(demo, extra):
    demo.pairing.begin()
    assert call(demo, extra=extra)[0] == 400
    key, code = request_pair(demo)
    assert demo.pairing.confirm(code)
    assert read(demo, key, extra=extra) == 400
    assert call(demo, LOGOUT, key, extra)[0] == 400
    assert read(demo, key) == 200


def test_concurrent_single_claim_and_confirmation(demo):
    demo.pairing.begin()
    with ThreadPoolExecutor(max_workers=6) as pool:
        responses = list(pool.map(lambda _: call(demo), range(6)))
        assert sorted(status for status, _ in responses) == [200] + [403] * 5
        data = json.loads(next(body for status, body in responses if status == 200))
        assert sum(pool.map(lambda _: demo.pairing.confirm(data["code"]), range(6))) == 1
        assert list(pool.map(lambda _: read(demo, data["handle"]), range(6))) == [200] * 6
    demo.pairing.revoke()
    assert read(demo, data["handle"]) == 403


def test_lifecycle(tmp_path):
    now = datetime.now(UTC)
    with serve(clock=lambda: now, cache_dir=tmp_path, browser_session=True) as demo:
        pairing = demo.pairing
        key, code = request_pair(demo)
        assert not pairing.confirm("wrong")
        assert not pairing.confirm(code)
        key, code = request_pair(demo)
        now += timedelta(seconds=60)
        assert not pairing.confirm(code)
        key, code = request_pair(demo)
        assert pairing.confirm(code)
        now += timedelta(seconds=59)
        assert read(demo, key) == 200
        now += timedelta(seconds=1)
        assert read(demo, key) == 403
        key, code = request_pair(demo)
        assert pairing.confirm(code)
        new_key, new_code = request_pair(demo)
        assert read(demo, key) == 403
        assert pairing.confirm(new_code)
        assert read(demo, new_key) == 200
    assert not pairing.authorized(new_key)
    assert not pairing.begin()


@pytest.mark.parametrize("interactive", [False, True])
def test_terminal_controls(monkeypatch, tmp_path, interactive):
    pairing = Mock()
    server = Mock(pairing=pairing, port=1)
    from contextlib import nullcontext

    monkeypatch.setattr(
        "madk_core.web_read_api.__main__.serve", lambda **kwargs: nullcontext(server)
    )
    monkeypatch.setattr(sys, "argv", ["demo", "--browser-session", "--cache-dir", str(tmp_path)])
    monkeypatch.setattr("madk_core.web_read_api.__main__._private_terminal", lambda: interactive)
    lines = iter(["pair", "confirm", "12345678", "revoke", "quit"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(lines))
    main()
    assert pairing.begin.called == interactive
    assert pairing.confirm.called == interactive
    pairing.revoke.assert_called_once()
