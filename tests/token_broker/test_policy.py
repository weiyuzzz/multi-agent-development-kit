import logging
import traceback
from concurrent.futures import ThreadPoolExecutor
from copy import copy
from dataclasses import replace

import pytest

from madk_core.token_broker import Broker, Client, Denied, Installation, MockIssuer, Scope
from madk_core.token_broker.__main__ import main

GRANT = Installation(
    42, 1, frozenset({2, 3}), frozenset({"metadata:read", "contents:write", "issues:write"})
)
STATE = Scope(frozenset({1}), frozenset({"metadata:read", "contents:write"}))
BUSINESS = Scope(frozenset({2, 3}), frozenset({"metadata:read", "contents:read", "issues:write"}))


class RecordingIssuer(MockIssuer):
    def __init__(self):
        super().__init__(GRANT)
        self.calls = []

    def mint(self, scope, now):
        self.calls.append(scope)
        return super().mint(scope, now)


@pytest.fixture
def setup_broker():
    now = [100]
    issuer = RecordingIssuer()
    return Broker(issuer, clock=lambda: now[0]), issuer, now


def test_exact_scopes_and_routes(setup_broker):
    broker, issuer, _ = setup_broker
    for op in ["get_contents", "put_contents"]:
        assert broker.project.call(op, 1).repository_id == 1
    for op in [
        "get_issue",
        "get_parent",
        "list_sub_issues",
        "list_comments",
        "post_comment",
        "get_commit",
        "get_branch",
        "compare",
    ]:
        for repo in (2, 3):
            assert broker.business.call(op, repo).repository_id == repo
    assert issuer.calls == [STATE, BUSINESS]


@pytest.mark.parametrize(
    "role,op,repo",
    [
        ("project", "get_contents", 2),
        ("business", "get_issue", 1),
        ("business", "post_comment", 4),
        ("project", "post_comment", 1),
        ("business", "put_contents", 2),
        ("business", "merge", 2),
        ("project", "get_contents", True),
        ("project", "put_contents", 1.0),
        ("project", "get_contents", "1"),
        ("business", "/user", 3),
    ],
)
def test_deny_before_mint(setup_broker, role, op, repo):
    broker, issuer, _ = setup_broker
    with pytest.raises(Denied):
        getattr(broker, role).call(op, repo)
    assert not issuer.calls


@pytest.mark.parametrize(
    "changes",
    [
        {"installation_id": True},
        {"installation_id": 0},
        {"project_repository_id": 2},
        {"business_ids": frozenset()},
        {"business_ids": frozenset({-1})},
        {"permissions": GRANT.permissions | {"actions:write"}},
        {"permissions": STATE.permissions},
    ],
)
def test_invalid_server_grant(changes):
    with pytest.raises(Denied):
        replace(GRANT, **changes)


def test_no_external_context(setup_broker, monkeypatch):
    broker, issuer, _ = setup_broker
    monkeypatch.setenv("GITHUB_INSTALLATION_ID", "42")
    with pytest.raises(Denied):
        Broker(None)
    for handle in [
        None,
        42,
        {"installation_id": 42},
        Client(broker),
        copy(broker.project),
        Broker(issuer).project,
    ]:
        with pytest.raises(Denied):
            broker.dispatch(handle, "put_contents", 1)
    with pytest.raises(TypeError):
        broker.project.call("put_contents", 1, installation_id=42)
    assert not issuer.calls


@pytest.mark.parametrize(
    "scope",
    [
        replace(STATE, repositories=frozenset({2})),
        replace(BUSINESS, repositories=frozenset({1, 2})),
        replace(STATE, permissions=GRANT.permissions),
        replace(BUSINESS, repositories=frozenset()),
    ],
)
def test_issuer_does_not_accept_widened_or_swapped_scope(scope):
    with pytest.raises(Denied):
        MockIssuer(GRANT).mint(scope, 0)


def test_concurrent_refresh_and_expiry(setup_broker):
    broker, issuer, now = setup_broker
    assert broker.project.call("get_contents", 1).expires_at == 3700
    now[0] = 3639
    assert broker.project.call("put_contents", 1).expires_at == 3700
    now[0] += 1
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: broker.project.call("get_contents", 1), range(32)))
    assert {r.expires_at for r in results} == {7240}
    assert issuer.calls == [STATE, STATE]
    now[0] = 7240
    assert broker.project.call("get_contents", 1).expires_at == 10840
    now[0] = 100
    with pytest.raises(Denied):
        broker.project.call("get_contents", 1)


def test_revocation_both_caches(setup_broker):
    broker, issuer, _ = setup_broker
    broker.project.call("put_contents", 1)
    broker.business.call("get_issue", 2)
    issuer.revoke()
    with pytest.raises(Denied):
        broker.project.call("put_contents", 1)
    with pytest.raises(Denied):
        broker.business.call("get_issue", 2)
    assert issuer.calls == [STATE, BUSINESS]


@pytest.mark.parametrize(
    "kind", ["missing", "copy", "other_issuer", "other_scope", "expired", "changed_grant"]
)
def test_wrong_mint_context(setup_broker, monkeypatch, kind):
    broker, issuer, now = setup_broker
    ticket = issuer.mint(STATE, now[0])
    bad = {
        "missing": None,
        "copy": replace(ticket),
        "other_issuer": MockIssuer(replace(GRANT, installation_id=99)).mint(STATE, 100),
        "other_scope": issuer.mint(BUSINESS, 100),
        "expired": issuer.mint(STATE, 0),
        "changed_grant": ticket,
    }[kind]
    if kind == "expired":
        now[0] = 3600
    if kind == "changed_grant":
        issuer.installation = replace(GRANT, installation_id=99)
    monkeypatch.setattr(issuer, "mint", lambda *_: bad)
    with pytest.raises(Denied):
        broker.project.call("put_contents", 1)


def test_failed_refresh_no_fallback_or_error_leaks(setup_broker, monkeypatch, caplog):
    broker, issuer, now = setup_broker
    caplog.set_level(logging.INFO)
    broker.project.call("put_contents", 1)
    now[0] = 3640
    marker = "synthetic-private-diagnostic"

    def fail(*_):
        raise RuntimeError(marker)

    monkeypatch.setattr(issuer, "mint", fail)
    for op in ("put_contents", marker):
        with pytest.raises(Denied) as caught:
            broker.project.call(op, 1)
        assert marker not in "".join(traceback.format_exception(caught.value))
        assert caught.value.__context__ is None
    assert marker not in caplog.text
    assert "broker denied" in caplog.text


def test_demo(capsys):
    main()
    output = capsys.readouterr().out
    assert "expires_at=7200" in output
    assert output.count("denied") == 3
