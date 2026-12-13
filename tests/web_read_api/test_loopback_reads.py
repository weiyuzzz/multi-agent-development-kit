import json
import socket
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta
from http.client import HTTPConnection
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from madk_core import monitoring
from madk_core.web_read_api import serve

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = Draft202012Validator(
    json.loads((ROOT / "schemas/monitoring/response.schema.json").read_text())
)
ALPHA = "/v1/projects/alpha/summary"
DENIED = {"schema_version": "1.0", "error": "forbidden"}


def get(demo, path=ALPHA, token=None, *, method="GET", headers=None):
    fields = {} if token is None else {"Authorization": f"Bearer {token}"}
    with closing(HTTPConnection("127.0.0.1", demo.port, timeout=5)) as client:
        client.request(method, path, headers=fields | (headers or {}))
        response = client.getresponse()
        assert response.getheader("Content-Type") == "application/json"
        assert response.getheader("Cache-Control") == "no-store"
        assert response.getheader("Access-Control-Allow-Origin") is None
        assert response.getheader("Server") is None
        data = json.loads(response.read())
        SCHEMA.validate(data)
        if response.status != 200:
            assert data == DENIED
        return response.status, data


@pytest.fixture
def demo():
    with serve() as instance:
        yield instance


@pytest.mark.parametrize(
    "suffix",
    ["summary", "agents", "workers", "assignments", "assignments/task", "sessions", "sessions/run"],
)
def test_read_scopes(demo, suffix):
    admin = demo.grant("operator")
    for project, subject, other in [("alpha", "alice", "bob"), ("beta", "bob", "alice")]:
        path = f"/v1/projects/{project}/{suffix}"
        assert get(demo, path) == (403, DENIED)
        assert get(demo, path, demo.grant(other)) == (403, DENIED)
        status, data = get(demo, path, demo.grant(subject))
        assert status == 200 and data["project_id"] == project
        assert data["resource"] == ("workers" if suffix == "agents" else suffix.split("/")[0])
        assert get(demo, path, admin)[1]["data"] == data["data"]
        if "/" in suffix:
            assert data["data"]["agent_id"] == f"{project}-worker"


def test_expiry_revocation_rotation_and_restart():
    now = [datetime(2026, 1, 1, tzinfo=UTC)]
    with serve(clock=lambda: now[0]) as instance:
        old = instance.grant("alice")
        current = instance.grant("alice")
        assert get(instance, token=old)[0] == 403
        now[0] += timedelta(seconds=59)
        assert get(instance, token=current)[1]["as_of"] == "2026-01-01T00:00:59Z"
        now[0] += timedelta(seconds=1)
        assert get(instance, token=current)[0] == 403
        fresh = instance.grant("alice")
        instance.revoke("alice")
        assert get(instance, token=fresh)[0] == 403
        admin = instance.grant("operator")
        assert get(instance, token=admin)[0] == 200
    with serve() as restarted:
        assert get(restarted, token=admin)[0] == 403


@pytest.mark.parametrize(
    "method", ["POST", "PUT", "DELETE", "PATCH", "OPTIONS", "TRACE", "CONNECT"]
)
def test_no_writes(demo, method):
    token = demo.grant("operator")
    assert get(demo, token=token, method=method) == (405, DENIED)
    assert get(demo, token=token)[0] == 200


@pytest.mark.parametrize(
    "headers",
    [
        {"X-Role": "admin"},
        {"X-Project": "beta"},
        {"X-User": "operator"},
        {"X-As-Of": "yesterday"},
        {"X-HTTP-Method-Override": "PUT"},
        {"Host": "example.invalid"},
        {"Origin": "https://example.invalid"},
        {"Content-Length": "1"},
        {"Transfer-Encoding": "chunked"},
        {"Cookie": "unexpected"},
    ],
)
def test_untrusted_headers(demo, headers):
    assert get(demo, token=demo.grant("alice"), headers=headers) == (400, DENIED)


@pytest.mark.parametrize(
    "path",
    [
        ALPHA + "?role=admin",
        ALPHA + "#detail",
        "/" + ALPHA,
        ALPHA + "/",
        ALPHA + "/extra",
        "/v1/projects/%61lpha/summary",
        "/v1/projects/../summary",
        "/v1/projects/alpha/settings",
        "http://example.invalid/v1/projects/alpha/summary",
    ],
)
def test_invalid_paths(demo, path):
    assert get(demo, path, demo.grant("operator"))[0] in (400, 403)


def test_duplicate_header_and_parser_errors(demo, capsys):
    token = demo.grant("operator")
    for request in [
        f"GET {ALPHA} HTTP/1.1\r\nHost: 127.0.0.1:{demo.port}\r\nAuthorization: Bearer {token}\r\nauthorization: Bearer {token}",
        "GET /private-marker invalid-version",
    ]:
        with socket.create_connection(("127.0.0.1", demo.port), timeout=3) as client:
            client.sendall((request + "\r\n\r\n").encode())
            with client.makefile("rb") as stream:
                response = stream.read()
        assert b"private-marker" not in response and token.encode() not in response
        assert response.endswith(b'"forbidden"}')
    assert capsys.readouterr() == ("", "")


def test_redacted_failures(demo, monkeypatch, caplog, capsys):
    token = demo.grant("alice")
    assert get(demo, "/v1/projects/alpha/sessions/absent", token) == (403, DENIED)
    assert get(demo, "/v1/projects/unknown/summary", token) == (403, DENIED)

    def fail(*args, **kwargs):
        raise RuntimeError("private-marker")

    monkeypatch.setattr(monitoring, "query", fail)
    assert get(demo, token=token) == (403, DENIED)
    assert capsys.readouterr() == ("", "")
    assert not caplog.records


def test_concurrent_isolation(demo):
    tokens = [demo.grant("alice"), demo.grant("bob")]

    def read(i):
        project = ("alpha", "beta")[i % 2]
        status, data = get(demo, f"/v1/projects/{project}/sessions/run", tokens[(i // 2) % 2])
        if i % 2 == (i // 2) % 2:
            assert status == 200 and data["data"]["project_id"] == project
        else:
            assert status == 403

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(read, range(48)))


def test_loopback_and_close_on_exception():
    with pytest.raises(RuntimeError, match="exit"), serve() as instance:
        assert 0 < instance.port <= 65535
        assert get(instance)[0] == 403
        raise RuntimeError("exit")
    with pytest.raises(RuntimeError, match="closed"):
        instance.grant("operator")
    with socket.socket() as sock:
        sock.settimeout(2)
        assert sock.connect_ex(("127.0.0.1", instance.port)) != 0


def test_only_ephemeral_ipv4_loopback(monkeypatch):
    bound = []
    original = socket.socket.bind

    def observe(sock, address):
        assert address == ("127.0.0.1", 0)
        original(sock, address)
        bound.append(sock.getsockname())

    monkeypatch.setattr(socket.socket, "bind", observe)
    with serve() as instance:
        assert bound == [("127.0.0.1", instance.port)]
        assert get(instance)[0] == 403


@pytest.mark.parametrize("limit", [None, 0.1, 2.5])
def test_cached_host_matches_worker_deadline_over_http(tmp_path, monkeypatch, limit):
    from madk_core.worker_host.service import WorkerHost
    from madk_core.worker_host.store import HostControl, StateStore

    # At this epoch subtracting two floats can turn exactly 0.1s into 0.100000143s.
    start = datetime.fromtimestamp(1700000000.1, UTC)
    now = start
    control = HostControl(StateStore(tmp_path), "alpha", "alice-worker")
    options = {} if limit is None else {"stale_after": limit}
    host = WorkerHost(control, clock=lambda: now.timestamp(), **options)
    row = {"project_id": "alpha", "agent_id": "alice-worker", "membership": "enabled"}
    snapshot = {"projects": [{"project_id": "alpha"}], "workers": [row]}
    monkeypatch.setattr("madk_core.web_read_api._snapshot", lambda: snapshot)

    with serve(clock=lambda: now) as instance:
        handle = instance.grant("alice")

        def check(expected, freshness):
            for resource in ("workers", "agents"):
                code, result = get(instance, f"/v1/projects/alpha/{resource}", handle)
                assert code == 200
                worker = result["data"][0]
                assert (worker["availability"], worker["freshness"]) == (expected, freshness)
                assert worker["host"]["online_status"] == row["host"]["online_status"]
                assert "workspace" not in json.dumps(result)

        with host.session():
            row["host"] = control.status(now.timestamp())
            assert row["host"]["stale_after_seconds"] == (limit or 10)
            check("online", "fresh")
            now += timedelta(seconds=limit or 10)
            assert control.status(now.timestamp())["online_status"] == "online"
            check("online", "fresh")
            now += timedelta(microseconds=1)
            assert control.status(now.timestamp())["online_status"] == "unknown"
            check("unknown", "stale")
            host.poll()
            check("unknown", "stale")
            row["host"] = control.status(now.timestamp())
            check("online", "fresh")
            row["host"].pop("stale_after_seconds")
            check("unknown", "unknown")
        row["host"] = control.status(now.timestamp())
        check("offline", "fresh")
