"""Loopback access boundaries for the private React workbench."""
from contextlib import closing
from http.client import HTTPConnection

from madk_core.web_read_api import serve


def test_isolated_grant_and_revocation(tmp_path, monkeypatch):
    monkeypatch.setattr("madk_core.web_read_api.load_build", lambda _: {"/": ("text/html", b"")})
    calls = []

    def source():
        calls.append(True)
        if len(calls) == 2:
            raise RuntimeError("private marker")
        if len(calls) == 3:
            demo.pairing.revoke()
        return {"project_id": "visible"}

    with serve(cache_dir=tmp_path, web_dist=tmp_path, browser_session=True,
               project_source=source) as demo:
        def read(key, expected):
            with closing(HTTPConnection("127.0.0.1", demo.port, timeout=4)) as conn:
                conn.request("GET", "/v1/workbench", headers={
                    "Sec-Fetch-Site": "same-origin", "X-MADK-Session": key,
                })
                response = conn.getresponse()
                assert response.status == expected
                assert response.getheader("Cache-Control") == "no-store"
                body = response.read()
                assert b"private marker" not in body
                assert (b"visible" in body) == (expected == 200)

        for scope in ({}, {"reviews": True}, {"workbench": True}):
            assert demo.pairing.begin()
            request = demo.pairing.request()
            assert demo.pairing.confirm(request["code"], **scope)
            key = request["handle"]
            if not scope.get("workbench"):
                read(key, 403)
        assert not calls
        assert not demo.pairing.authorized(key)
        assert not demo.pairing.authorized(key, reviews=True)
        read(key, 200)
        read(key, 503)
        read(key, 403)
        read(key, 403)
        assert len(calls) == 3


def test_workbench_grant_expires_without_extending_progress():
    from datetime import UTC, datetime, timedelta

    from madk_core.web_read_api.pairing import Pairing

    now = datetime.now(UTC)
    pairing = Pairing(lambda: now)
    pairing.begin()
    request = pairing.request()
    assert pairing.confirm(request["code"], workbench=True)
    now += timedelta(minutes=14)
    assert pairing.authorized(request["handle"], workbench=True)
    assert not pairing.authorized(request["handle"])
    now += timedelta(minutes=1)
    assert not pairing.authorized(request["handle"], workbench=True)
