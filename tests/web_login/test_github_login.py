import secrets
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest

from madk_core.web_login import create_app, github_login
from madk_core.web_login.registry import Registry

from .test_account_api import ADD
from .test_web_login import HEADERS, ORIGIN


@pytest.mark.parametrize(
    "identity,scope,ok", [(42, "", True), (43, "", False), (42, "repo", False), (True, "", False)]
)
@pytest.mark.parametrize("issuer", ["https://github.com/login/oauth", "https://github.com"])
def test_github_identity(tmp_path, monkeypatch, identity, scope, ok, issuer):
    provider = github_login.GitHubLogin("client", secrets.token_urlsafe())
    client = create_app(ORIGIN, provider, {"42": "Owner"}, tmp_path).test_client()
    start = client.post("/auth/login", headers=HEADERS, json={}).json["location"]
    assert start.startswith("https://github.com/login/oauth/authorize?")
    query = parse_qs(urlsplit(start).query, keep_blank_values=True)
    assert query["scope"] == [""]
    assert query["code_challenge_method"] == ["S256"]
    calls = []

    def fetch(url, **kwargs):
        calls.append(url)
        if "data" in kwargs:
            assert kwargs["data"]["redirect_uri"] == ORIGIN + "/auth/callback"
            return {"scope": scope, "token_type": "bearer", "access_token": secrets.token_urlsafe()}
        return {"id": identity, "login": "same-name", "type": "User"}

    monkeypatch.setattr(github_login, "_fetch", fetch)
    callback = "/auth/callback?" + urlencode(
        {"state": query["state"][0], "code": secrets.token_urlsafe(), "iss": issuer}
    )
    if issuer == "https://github.com":
        assert client.get(callback).location == "/login?failed=1"
        assert calls == []
        return
    assert client.get(callback).location == ("/login" if ok else "/login?failed=1")
    assert client.get("/auth/session").status_code == (200 if ok else 401)
    assert calls == ["https://github.com/login/oauth/access_token"] + (
        [] if scope else ["https://api.github.com/user"]
    )


def test_one_owner_assigns_execution_accounts_per_project(tmp_path):
    registry = Registry(tmp_path)
    for i in range(8):
        registry.accounts.change(
            dict(
                ADD,
                platform="codex",
                account_id=f"account-{i}",
                platform_account_id=f"pilot-{i}",
                version=i,
            ),
            "owner",
        )

    def apply(project, **command):
        command.update(project=project, version=len(registry.load()[1]))
        registry.change(command, "owner")

    for project in ("alpha", "beta"):
        apply(project, action="create", name=project, repos=["org/" + project])
        for i in range(2):
            apply(project, action="add", agent=f"agent-{i}", account=f"account-{i}")
        assert registry.load()[0][project]["leader"] is None
        apply(project, action="leader", agent="agent-0" if project == "alpha" else "agent-1")
    projects, _ = registry.load()
    assert projects["alpha"]["leader"] == "agent-0"
    assert projects["beta"]["leader"] == "agent-1"
    assert projects["alpha"]["members"] == projects["beta"]["members"]
    assert len(registry.active_account_ids()) == 8
