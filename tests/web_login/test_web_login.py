"""Isolated provider, ephemeral keys, no GitHub or Worker configuration."""

import json
import secrets
import time
from urllib.parse import parse_qs, urlencode, urlsplit

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from madk_core.web_login import ABSOLUTE, IDLE, SESSION, create_app, oidc

ORIGIN = "https://localhost"
ISSUER = "https://accounts.example.invalid"
HEADERS = {"Origin": ORIGIN}


@pytest.fixture(scope="module")
def signing_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def fixture(monkeypatch, signing_key, tmp_path, request):
    config = {"now": 0, "claims": {}}

    def fetch(url, **kwargs):
        if url == ISSUER + "/.well-known/openid-configuration":
            return {
                "issuer": ISSUER,
                "authorization_endpoint": ISSUER + "/authorize",
                "jwks_uri": ISSUER + "/keys",
                "token_endpoint": ISSUER + "/token",
                "id_token_signing_alg_values_supported": ["RS256"],
                "code_challenge_methods_supported": ["S256"],
            }
        if url == ISSUER + "/keys":
            key = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(signing_key.public_key()))
            return {"keys": [{**key, "kid": "test"}]}
        assert url == ISSUER + "/token"
        data = kwargs["data"]
        assert data["redirect_uri"] == ORIGIN + "/auth/callback"
        assert data["code_verifier"] and data["grant_type"] == "authorization_code"
        config["exchanges"] = config.get("exchanges", 0) + 1
        now = int(time.time())
        claims = {
            "iss": ISSUER,
            "sub": "member",
            "aud": "web",
            "iat": now,
            "exp": now + 60,
            "nonce": config["nonce"],
            "role": "admin",
            **config["claims"],
        }
        return {
            "id_token": jwt.encode(claims, signing_key, algorithm="RS256", headers={"kid": "test"})
        }

    monkeypatch.setattr(oidc, "_fetch", fetch)
    provider = oidc.Provider.discover(
        ISSUER, "web", secrets.token_urlsafe(), require_mfa=getattr(request, "param", False)
    )
    app = create_app(
        ORIGIN, provider, {"member": "测试成员"}, tmp_path, clock=lambda: config["now"]
    )
    (tmp_path / "index.html").write_text("isolated", encoding="utf-8")
    return app.test_client(), config


def begin(client, config):
    result = client.post("/auth/login", json={}, headers=HEADERS)
    assert result.status_code == 200
    params = parse_qs(urlsplit(result.json["location"]).query)
    assert params["code_challenge_method"] == ["S256"]
    config["nonce"] = params["nonce"][0]
    return "/auth/callback?" + urlencode(
        {"state": params["state"][0], "code": secrets.token_urlsafe()}
    )


def login(client, config):
    path = begin(client, config)
    result = client.get(path)
    assert result.location == "/login"
    assert result.headers["Cache-Control"] == "no-store"
    cookie = client.get_cookie(SESSION)
    assert cookie.secure and cookie.http_only and cookie.same_site == "Lax" and cookie.origin_only
    assert client.get(path).location == "/login?failed=1"
    assert config["exchanges"] == 1
    identity = client.get("/auth/session").json
    assert identity["name"] == "测试成员"
    assert set(identity) == {"name", "authenticated", "csrf", "expiresIn"}
    return identity


def test_identity_only_and_logout(fixture):
    client, config = fixture
    assert client.get("/").location == "/login"
    assert client.get("/login").data == b"isolated"
    assert client.get("/auth/session", headers={"X-User": "member"}).status_code == 401
    identity = login(client, config)
    assert client.get("/v1/workbench").status_code == 404
    assert client.post("/auth/logout", headers=HEADERS, json={}).status_code == 403
    assert client.get("/auth/session").status_code == 200
    headers = {**HEADERS, "X-MADK-CSRF": identity["csrf"]}
    previous = client.get_cookie(SESSION)
    assert client.post("/auth/logout", headers=headers, json={}).status_code == 200
    assert client.get_cookie(SESSION) is None
    client.set_cookie(SESSION, previous.value)
    assert client.get("/auth/session").status_code == 401


@pytest.mark.parametrize(
    "change",
    [
        {"nonce": "unexpected"},
        {"iss": "other"},
        {"sub": "unknown"},
        {"aud": "other"},
        {"azp": "other"},
        {"exp": 1},
    ],
)
def test_unverified_or_unmapped_identity(fixture, change):
    client, config = fixture
    config["claims"] = change
    response = client.get(begin(client, config))
    assert response.location == "/login?failed=1"
    assert client.get("/auth/session").status_code == 401


def test_expiry_and_clock(fixture):
    client, config = fixture
    login(client, config)
    for now in range(IDLE - 1, ABSOLUTE, IDLE - 1):
        config["now"] = now
        assert client.get("/auth/session").status_code == 200
    config["now"] = ABSOLUTE
    assert client.get("/auth/session").status_code == 401


@pytest.mark.parametrize("elapsed", [-1, IDLE])
def test_idle(fixture, elapsed):
    client, config = fixture
    login(client, config)
    config["now"] = elapsed
    assert client.get("/auth/session").status_code == 401


def test_flow_lifetime_and_duplicate_parameters(fixture):
    client, config = fixture
    assert client.get(begin(client, config) + "&code=duplicate").location == "/login?failed=1"
    path = begin(client, config)
    config["now"] = 300
    assert client.get(path).location == "/login?failed=1"
    assert "exchanges" not in config


def test_origin_and_login_budget(fixture):
    client, _ = fixture
    assert client.post("/auth/login", json={}).status_code == 403
    assert client.post("/auth/login", headers=HEADERS, json={"role": "admin"}).status_code == 403
    assert client.get("/auth/session", base_url="https://unrelated.invalid").status_code == 400
    for _ in range(12):
        assert client.post("/auth/login", headers=HEADERS, json={}).status_code == 200
    assert client.post("/auth/login", headers=HEADERS, json={}).status_code == 429


def test_restart_and_recovery(fixture, tmp_path):
    client, config = fixture
    login(client, config)
    replacement = create_app(ORIGIN, None, {"other": "new"}, tmp_path).test_client()
    replacement.set_cookie(SESSION, client.get_cookie(SESSION).value)
    assert replacement.get("/auth/session").status_code == 401


@pytest.mark.parametrize(
    "origin", ["http://localhost", "https://public.invalid", "https://localhost/path"]
)
def test_private_origin_required(tmp_path, origin):
    with pytest.raises(ValueError):
        create_app(origin, None, {"member": "one"}, tmp_path)


def test_recovery_configuration(tmp_path):
    from madk_core.web_login.__main__ import unique_accounts

    with pytest.raises(ValueError):
        unique_accounts([("member", "a"), ("member", "b")])
    with pytest.raises(ValueError):
        create_app(ORIGIN, None, {"first": "same", "second": "same"}, tmp_path)


def test_provider_unavailable(fixture, monkeypatch):
    client, config = fixture
    path = begin(client, config)

    def unavailable(*args, **kwargs):
        raise OSError("private provider detail")

    monkeypatch.setattr(oidc, "_fetch", unavailable)
    response = client.get(path)
    assert response.location == "/login?failed=1"
    assert b"private provider detail" not in response.data
    assert client.get("/auth/session").status_code == 401


@pytest.mark.parametrize("fixture", [True], indirect=True)
@pytest.mark.parametrize("amr", [None, "mfa", ["pwd"], ["pwd", "mfa"], ["mfa", 1]])
def test_mfa_claim(fixture, amr):
    client, config = fixture
    if amr is not None:
        config["claims"] = {"amr": amr}
    ok = amr == ["pwd", "mfa"]
    assert client.get(begin(client, config)).location == ("/login" if ok else "/login?failed=1")
    assert client.get("/auth/session").status_code == (200 if ok else 401)
