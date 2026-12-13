"""Exercise the isolated host status listener over real loopback HTTP."""

import json
from contextlib import closing
from datetime import UTC, datetime, timedelta
from http.client import HTTPConnection

import pytest

from madk_core.web_access import Authority, Grant
from madk_core.web_read_api import serve_status


def request(api, path, token=None, method="GET", **headers):
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with closing(HTTPConnection("127.0.0.1", api.port, timeout=5)) as client:
        client.request(method, "/v1/projects/" + path, headers=headers)
        response = client.getresponse()
        assert response.getheader("Cache-Control") == "no-store"
        body = response.read()
        assert b"private" not in body
        if token:
            assert token.encode() not in body
        result = json.loads(body)
        if response.status != 200:
            assert result == {"schema_version": "1.0", "error": "forbidden"}
        return response.status, result


@pytest.fixture
def state():
    now = [datetime(2026, 1, 1, tzinfo=UTC)]
    auth = Authority(leaders={"a": "lead", "b": "other"}, clock=lambda: now[0])
    auth.provision("lead", Grant("leader", frozenset({"a", "b"})))
    auth.provision("admin", Grant("admin", frozenset({"a"})))
    snapshot = {
        "projects": [{"project_id": p, "secret": "private"} for p in ("a", "b")],
        "workers": [
            {
                "project_id": p,
                "agent_id": "w",
                "membership": "enabled",
                "assignment_id": "job",
                "credential": "private",
                "availability": "online",
                "heartbeat_at": "2026-01-01T00:00:00Z",
                "quota_remaining_percent": 90,
            }
            for p in ("a", "b")
        ],
        "assignments": [
            {
                "project_id": p,
                "assignment_id": "job",
                "agent_id": "w",
                "issue_ref": "private/repo#1",
                "status": status,
                "lease_status": "held",
                "session_id": "private",
                "notes": "private",
            }
            for p, status in (("a", "active"), ("b", "blocked"))
        ],
    }
    return auth, now, snapshot


def test_status_refresh_and_projection(state, capsys):
    auth, _, snapshot = state
    with serve_status(authority=auth, load_snapshot=lambda project: snapshot) as api:
        token = api.grant("lead")
        status, result = request(api, "a/status", token)
        assert status == 200
        assert result == {
            "schema_version": "1.0",
            "project_id": "a",
            "resource": "status",
            "as_of": "2026-01-01T00:00:00Z",
            "data": {
                "workers": 1,
                "assignments": 1,
                "by_availability": {"online": 1},
                "by_status": {"active": 1},
            },
        }
        snapshot["assignments"][0]["status"] = "completed"
        for resource, key, expected in [
            (
                "workers",
                "w",
                {
                    "agent_id": "w",
                    "membership": "enabled",
                    "availability": "online",
                    "freshness": "fresh",
                    "assignment_id": "job",
                },
            ),
            (
                "assignments",
                "job",
                {
                    "assignment_id": "job",
                    "agent_id": "w",
                    "status": "completed",
                    "lease_status": "held",
                },
            ),
        ]:
            path = "a/" + resource
            assert request(api, path, token)[1]["data"] == [expected]
            assert request(api, path + "/" + key, token)[1]["data"] == expected
            assert request(api, path + "/missing", token)[0] == 403
        assert request(api, "a/status", token)[1]["data"]["by_status"] == {"completed": 1}
    assert capsys.readouterr() == ("", "")


def test_denied_requests_never_load(state):
    auth, now, snapshot = state
    loads = []

    def load(project):
        loads.append(project)
        return snapshot

    with serve_status(authority=auth, load_snapshot=load) as api:
        for subject in ("lead", "admin"):
            old = api.grant(subject)
            token = api.grant(subject)
            for resource in ("status", "workers/w", "assignments/job"):
                assert request(api, "a/" + resource)[0] == 403
                assert request(api, "b/" + resource, token)[0] == 403
                assert request(api, "a/" + resource, old)[0] == 403
            api.revoke(subject)
            assert request(api, "a/status", token)[0] == 403
        token = api.grant("admin")
        for method in ("POST", "PUT", "DELETE", "PATCH"):
            assert request(api, "a/status", token, method)[0] == 405
        for path in ("a/sessions", "a/progress", "a/status?role=admin", "a/workers/%77"):
            assert request(api, path, token)[0] == 400
        assert request(api, "a/status", token, **{"X-Role": "admin"})[0] == 400
        now[0] += timedelta(seconds=60)
        assert request(api, "a/status", token)[0] == 403
    assert not loads


def test_failure_conflict_and_revocation_during_load(state, capsys):
    auth, _, snapshot = state

    def load(project):
        assert project == "a"
        auth.provision("lead", None)
        return snapshot

    with serve_status(authority=auth, load_snapshot=load) as api:
        assert request(api, "a/status", api.grant("lead"))[0] == 403
    with serve_status(authority=auth, load_snapshot=lambda _: snapshot) as api:
        token = api.grant("admin")
        snapshot["workers"].append(dict(snapshot["workers"][0], assignment_id=None))
        assert request(api, "a/status", token)[0] == 403
        del snapshot["workers"]
        assert request(api, "a/workers", token)[0] == 403
    assert capsys.readouterr() == ("", "")


def test_source_error_and_empty_project(state, capsys):
    auth, _, _ = state
    calls = []

    def load(project):
        calls.append(project)
        if len(calls) == 1:
            raise RuntimeError("private")
        return {"projects": [{"project_id": project}], "workers": [], "assignments": []}

    with serve_status(authority=auth, load_snapshot=load) as api:
        token = api.grant("admin")
        assert request(api, "a/status", token)[0] == 403
        assert request(api, "a/status", token)[1]["data"] == {
            "workers": 0,
            "assignments": 0,
            "by_availability": {},
            "by_status": {},
        }
        assert calls == ["a", "a"]
    assert capsys.readouterr() == ("", "")
