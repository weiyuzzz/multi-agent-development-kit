import json
from copy import copy, deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from madk_core import monitoring
from madk_core.read_access import Authority, Grant, ReadAPI, Session
from madk_core.read_access.__main__ import demo

SCHEMAS = Path(__file__).resolve().parents[2] / "schemas"
REQUEST = Draft202012Validator(json.loads((SCHEMAS / "monitoring/request.schema.json").read_text()))
RESPONSE = Draft202012Validator(
    json.loads((SCHEMAS / "monitoring/response.schema.json").read_text())
)
GET = {"method": "GET", "project_id": "alpha", "resource": "summary"}
DENIED = {"schema_version": "1.0", "error": "forbidden"}
TTL = timedelta(minutes=5)


@pytest.fixture
def snapshot():
    result = {key: [] for key in ("projects", "workers", "assignments", "sessions")}
    for project, quota in [("alpha", 0), ("beta", 87)]:
        result["projects"].append({"project_id": project})
        worker = {
            "project_id": project,
            "agent_id": f"{project}-worker",
            "raw_log": "private-marker",
        }
        result["workers"].append(dict(worker, membership="enabled", quota_remaining_percent=quota))
        link = dict(worker, assignment_id="same", session_id="same")
        result["assignments"].append(dict(link, issue_ref=f"example/{project}#1", status="active"))
        result["sessions"].append(dict(link, status="active"))
    result["sessions"].append(dict(result["sessions"][-1], session_id="beta-only"))
    return result


@pytest.fixture
def now():
    return [datetime(2026, 1, 1, tzinfo=UTC)]


@pytest.fixture
def authority(now):
    auth = Authority(leaders={"alpha": "alice", "beta": "bob"}, clock=lambda: now[0])
    both = frozenset({"alpha", "beta"})
    auth.provision("admin", Grant("admin", both))
    # An over-broad project list cannot turn Alice into the Leader of beta.
    auth.provision("alice", Grant("leader", both))
    auth.provision("bob", Grant("leader", frozenset({"beta"})))
    auth.provision("limited", Grant("admin", frozenset({"alpha"})))
    return auth


@pytest.fixture
def api(authority, snapshot):
    return ReadAPI(authority, snapshot)


@pytest.mark.parametrize(
    "resource,detail",
    [
        ("summary", None),
        ("workers", None),
        ("assignments", None),
        ("sessions", None),
        ("assignments", "same"),
        ("sessions", "same"),
    ],
)
def test_project_isolation(api, authority, snapshot, resource, detail):
    before = deepcopy(snapshot)
    alice = authority.issue("alice", ttl=TTL)
    bob = authority.issue("bob", ttl=TTL)
    admin = authority.issue("admin", ttl=TTL)
    limited = authority.issue("limited", ttl=TTL)
    req = dict(GET, resource=resource)
    if detail:
        req["detail_id"] = detail
    REQUEST.validate(req)
    beta = dict(req, project_id="beta")
    for principal, allowed, blocked in [(alice, req, beta), (bob, beta, req), (limited, req, beta)]:
        result = api.read(allowed, session=principal)
        RESPONSE.validate(result)
        assert result["project_id"] == allowed["project_id"]
        assert result == api.read(allowed, session=admin)
        assert blocked["project_id"] not in json.dumps(result)
        assert "private-marker" not in json.dumps(result)
        assert api.read(blocked, session=principal) == DENIED
    if resource == "summary":
        assert api.read(req, session=alice)["data"]["sessions"] == 1
        assert api.read(beta, session=bob)["data"]["sessions"] == 2
    if resource == "workers":
        assert api.read(req, session=alice)["data"][0]["quota_remaining_percent"] == 0
    assert before == snapshot


@pytest.mark.parametrize(
    "extra",
    [
        {"role": "admin"},
        {"authorized_projects": ["beta"]},
        {"subject": "admin"},
        {"tailscale_user": "admin"},
        {"session": "alice"},
        {"as_of": "2020-01-01T00:00:00Z"},
        {"detail_id": "unavailable"},
        {"project_id": "*"},
        {"method": "POST"},
        {"method": "PUT"},
        {"method": "PATCH"},
        {"method": "DELETE"},
        {"method": "HEAD"},
        {"resource": "change_leader"},
        {"resource": "membership"},
        {"resource": ["workers"]},
        {"project_id": None},
    ],
)
def test_reject_untrusted_fields_before_query(authority, api, monkeypatch, extra):
    req = GET | extra
    assert not REQUEST.is_valid(req)
    monkeypatch.setattr(monitoring, "query", lambda *_a, **_kw: pytest.fail("unexpected lookup"))
    for name in ("admin", "alice"):
        assert api.read(req, session=authority.issue(name, ttl=TTL)) == DENIED


def test_session_identity(authority, api, now, monkeypatch):
    foreign = Authority(leaders={}, clock=lambda: now[0])
    foreign.provision("admin", Grant("admin", frozenset({"alpha"})))
    alice = authority.issue("alice", ttl=TTL)
    monkeypatch.setattr(monitoring, "query", lambda *_a, **_kw: pytest.fail("unexpected lookup"))
    assert api.read(GET) == DENIED
    for handle in [
        Session(),
        copy(alice),
        "alice",
        {"role": "admin"},
        foreign.issue("admin", ttl=TTL),
    ]:
        assert api.read(GET, session=handle) == DENIED
    for project in ("beta", "nonexistent"):
        assert api.read(dict(GET, project_id=project), session=alice) == DENIED


def test_expiry_logout_and_revoke(authority, api, now):
    first = authority.issue("alice", ttl=TTL)
    second = authority.issue("alice", ttl=TTL)
    authority.logout(first)
    assert api.read(GET, session=first) == DENIED
    now[0] += TTL - timedelta(microseconds=1)
    assert api.read(GET, session=second)["project_id"] == "alpha"
    now[0] += timedelta(microseconds=1)
    assert api.read(GET, session=second) == DENIED
    handles = [authority.issue("alice", ttl=TTL) for _ in range(2)]
    authority.provision("alice", None)
    with pytest.raises(ValueError):
        authority.issue("alice", ttl=TTL)
    authority.provision("alice", Grant("leader", frozenset({"alpha"})))
    for handle in handles:
        assert api.read(GET, session=handle) == DENIED
    assert api.read(GET, session=authority.issue("alice", ttl=TTL))["project_id"] == "alpha"


def test_role_change_and_clock_rollback(authority, api, now):
    old = authority.issue("admin", ttl=TTL)
    authority.provision("admin", Grant("admin", frozenset({"alpha"})))
    assert api.read(GET, session=old) == DENIED
    fresh = authority.issue("admin", ttl=TTL)
    now[0] -= TTL
    assert api.read(GET, session=fresh) == DENIED
    now[0] += TTL
    assert api.read(GET, session=fresh) == DENIED


@pytest.mark.parametrize(
    "role,projects",
    [("worker", {"alpha"}), ("leader", set()), ("admin", {"*"}), ("admin", {"alpha", "bad/path"})],
)
def test_invalid_grant(role, projects):
    with pytest.raises(ValueError):
        Grant(role, frozenset(projects))


def test_response_errors_are_uniform(authority, api, snapshot, monkeypatch, caplog):
    session = authority.issue("alice", ttl=TTL)
    for detail in ("beta-only", "absent"):
        assert api.read(dict(GET, resource="sessions", detail_id=detail), session=session) == DENIED
    snapshot["workers"][0]["membership"] = "private-marker"
    assert api.read(GET, session=session) == DENIED

    def fail(*args, **kwargs):
        assert kwargs["authorized_projects"] == frozenset({"alpha"})
        raise RuntimeError("private-marker")

    monkeypatch.setattr(monitoring, "query", fail)
    assert api.read(GET, session=session) == DENIED
    assert "private-marker" not in caplog.text


def test_demo():
    REQUEST.check_schema(REQUEST.schema)
    rows = list(demo())
    for row in rows:
        RESPONSE.validate(row)
    assert [row.get("project_id") for row in rows] == ["alpha", None, "beta", None, None, None]
