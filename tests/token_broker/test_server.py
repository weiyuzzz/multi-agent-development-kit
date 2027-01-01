import base64
import json
import secrets
from concurrent.futures import ThreadPoolExecutor
from copy import copy
from datetime import UTC, datetime
from unittest.mock import Mock

import pytest

from madk_core.github_adapter import GitHubProjectAdapter
from madk_core.github_client import GitHubApiError
from madk_core.token_broker import PROJECT, Denied, Installation, server

STATE = "/repos/org/state/contents/.madk/project.json"
ISSUE = "/repos/org/work/issues/1"


@pytest.fixture
def host(monkeypatch):
    grant = Installation(7, 10, frozenset({20}), PROJECT | {"issues:write"})
    names = {10: "org/state", 20: "org/work"}
    now = [1000]
    app = Mock()
    clients = []

    def issue(path, body):
        return {
            "token": secrets.token_hex(),
            "permissions": body["permissions"],
            "repository_selection": "selected",
            "repositories": [{"id": i, "full_name": names[i]} for i in body["repository_ids"]],
            "expires_at": datetime.fromtimestamp(now[0] + 3600, UTC).isoformat(),
        }

    app.post_json.side_effect = issue
    jwt = object()
    monkeypatch.setattr(server, "_jwt", lambda *args: jwt)

    def client(value):
        if value is jwt:
            return app
        item = Mock()
        clients.append(item)
        item.request_json.return_value = len(clients)
        return item

    monkeypatch.setattr(server, "_client", client)
    return server.ServerBroker(grant, names, 1, object(), clock=lambda: now[0]), app, clients, now


def _delay_mint(app, now, remaining):
    issue = app.post_json.side_effect

    def delayed(path, body):
        now[0] += 2
        expiry = datetime.fromtimestamp(now[0] + remaining, UTC).isoformat()
        return issue(path, body) | {"expires_at": expiry}

    app.post_json.side_effect = delayed


@pytest.mark.parametrize("remaining", [61, 3600])
def test_mint_ttl_measured_when_response_arrives(host, remaining):
    broker, app, clients, now = host
    _delay_mint(app, now, remaining)
    assert broker.client.get_json(STATE) == 1
    now[0] += remaining - 61
    assert broker.client.get_json(STATE) == 1
    now[0] += 1
    assert broker.client.get_json(STATE) == 2
    assert len(clients) == 2


@pytest.mark.parametrize("remaining", [60, 3601])
def test_delayed_mint_outside_lifetime_rejected_before_binding(host, remaining):
    broker, app, clients, now = host
    _delay_mint(app, now, remaining)
    with pytest.raises(Denied):
        broker.client.get_json(STATE)
    assert not clients


def test_clock_rollback_during_mint_is_rejected(host):
    broker, app, clients, now = host
    issue = app.post_json.side_effect
    now[0] = 1000.75

    def rollback(path, body):
        now[0] -= 0.25
        return issue(path, body)

    app.post_json.side_effect = rollback
    with pytest.raises(Denied):
        broker.client.get_json(STATE)
    assert not clients


def test_dispatch_rechecks_expiry_after_mint(host):
    broker, _, clients, _ = host
    broker._clock = Mock(side_effect=[1000, 1002, 4540])
    with pytest.raises(Denied):
        broker.client.get_json(STATE)
    assert len(clients) == 1
    clients[0].request_json.assert_not_called()


def test_routes_and_refresh(host):
    broker, app, clients, now = host
    c = broker.client
    assert c.get_json(STATE) == 1
    assert c.post_json(ISSUE + "/comments", {}) == 2
    assert c.get_json(ISSUE) == 2
    assert [call.args for call in app.post_json.call_args_list] == [
        (
            "/app/installations/7/access_tokens",
            {"repository_ids": [10], "permissions": {"metadata": "read", "contents": "write"}},
        ),
        (
            "/app/installations/7/access_tokens",
            {
                "repository_ids": [20],
                "permissions": {"metadata": "read", "contents": "read", "issues": "write"},
            },
        ),
    ]
    now[0] += 3540
    with ThreadPoolExecutor(4) as pool:
        assert list(pool.map(c.get_json, [STATE] * 8)) == [3] * 8
    assert len(clients) == 3
    now[0] += 1
    app.post_json.side_effect = RuntimeError()
    with pytest.raises(Denied):
        c.get_json(ISSUE)
    assert clients[1].request_json.call_count == 2


@pytest.mark.parametrize(
    "change",
    [
        {"permissions": {"contents": "write", "issues": "write"}},
        {"installation_id": 8},
        {"repository_selection": "all"},
        {"repositories": []},
        {"repositories": [{"id": 20, "full_name": "org/state"}]},
        {"expires_at": "1970-01-01T00:00:01Z"},
        {"expires_at": "2099-01-01T00:00:00Z"},
        {"token": ""},
    ],
)
def test_bad_grants_never_reach_transport(host, change):
    broker, app, clients, _ = host
    issue = app.post_json.side_effect
    app.post_json.side_effect = lambda *args: issue(*args) | change
    with pytest.raises(Denied):
        broker.client.get_json(STATE)
    assert not clients


@pytest.mark.parametrize(
    "path",
    [
        "/repos/org/state/issues/1",
        STATE.replace("state", "work"),
        "/repos/org/other/issues/1",
        STATE + "/../config",
        ISSUE + "?other",
        "//example.org",
    ],
)
def test_no_mint_for_wrong_route(host, path):
    broker, app, _, _ = host
    with pytest.raises(Denied):
        broker.client.get_json(path)
    app.post_json.assert_not_called()


def test_binding(host):
    broker, _, _, _ = host
    assert server.installation_for(broker.client, "org/state") == 7
    for client, name in [(copy(broker.client), "org/state"), (broker.client, "org/work")]:
        with pytest.raises(Denied):
            server.installation_for(client, name)
    with pytest.raises(ValueError):
        GitHubProjectAdapter(broker.client, "org/state", broker_verified_installation_id=7)
    broker.client.get_json(STATE)
    broker.client.get_json(ISSUE)
    broker._cache[PROJECT] = broker._cache[server.BUSINESS]
    with pytest.raises(Denied):
        broker.client.get_json(STATE)


def test_revocation_and_redaction(host, caplog):
    broker, app, clients, _ = host
    broker.client.get_json(STATE)
    clients[0].request_json.side_effect = GitHubApiError("private diagnostic", status_code=401)
    for path in [STATE, ISSUE]:
        with pytest.raises(Denied) as caught:
            broker.client.get_json(path)
        assert caught.value.__context__ is None
    app.post_json.assert_called_once()
    assert "private diagnostic" not in caplog.text


def test_explicit_revocation(host):
    broker, app, _, _ = host
    broker.revoke()
    with pytest.raises(Denied):
        broker.client.get_json(STATE)
    app.post_json.assert_not_called()


def test_signing():
    rsa = pytest.importorskip("cryptography.hazmat.primitives.asymmetric.rsa")
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    body, sig = server._jwt(key, 123, 1000).encode().rsplit(b".", 1)
    key.public_key().verify(
        base64.urlsafe_b64decode(sig + b"=="), body, padding.PKCS1v15(), hashes.SHA256()
    )
    assert json.loads(base64.urlsafe_b64decode(body.split(b".")[1] + b"==")) == {
        "iss": "123",
        "iat": 940,
        "exp": 1480,
    }


def test_mint_failure_cannot_become_user_probe(host):
    broker, app, _, _ = host
    app.post_json.side_effect = GitHubApiError("forbidden", status_code=403)
    with pytest.raises(Denied):
        broker.client.get_json("/user")


def test_repeated_value_across_scopes(host):
    broker, app, _, _ = host
    value = secrets.token_hex()
    mint = app.post_json.side_effect
    app.post_json.side_effect = lambda *args: mint(*args) | {"token": value}
    broker.client.get_json(STATE)
    with pytest.raises(Denied):
        broker.client.get_json(ISSUE)


def test_adapter_resolves_minted_installation(host):
    import hashlib

    broker, app, clients, _ = host
    secret = secrets.token_hex()
    registry = {
        "schema_version": "1.0",
        "agents": [
            {
                "agent_id": "agent",
                "account_id": "account",
                "github_installation_id": 7,
                "credential_sha256": hashlib.sha256(secret.encode()).hexdigest(),
                "status": "enabled",
            }
        ],
    }
    adapter = GitHubProjectAdapter(broker.client, "org/state")
    broker.client.get_json(STATE)
    clients[0].request_json.side_effect = [
        {
            "type": "file",
            "encoding": "base64",
            "sha": "abc",
            "content": base64.b64encode(json.dumps(registry).encode()).decode(),
        },
        GitHubApiError("unavailable", status_code=403),
    ]
    actor, _ = adapter._authenticate_actor(secret, "agent")
    assert actor["authenticated_identity_type"] == "installation"
    app.post_json.assert_called_once()


@pytest.mark.parametrize(
    "method,path",
    [
        ("PUT", "/repos/org/work/pulls/7/merge"),
        ("DELETE", "/repos/org/work/git/refs/heads/feature"),
        ("DELETE", "/repos/org/work"),
    ],
)
def test_unapproved_mutations_never_reach_transport(host, method, path):
    broker, app, clients, _ = host
    with pytest.raises(Denied):
        broker.client.request_json(method, path)
    app.post_json.assert_not_called()
    assert clients == []
