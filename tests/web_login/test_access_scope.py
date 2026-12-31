import json
import secrets
from urllib.parse import urlencode

import pytest

from madk_core.web_login import create_app
from madk_core.web_login.access import Policy

ORIGIN = "https://localhost"


class Provider:
    issuer = "https://identity.invalid"

    def start(self, callback, flow):
        return callback + "?" + urlencode({"state": flow.state, "code": secrets.token_urlsafe()})

    def identify(self, *args):
        return "subject"


def setup(tmp_path, role="leader", **options):
    path = tmp_path / "policy.json"
    data = {
        "issuer": Provider.issuer,
        "expires": 100,
        "principals": {
            "subject": {"actor": "a", "role": role, "projects": ["one", "two"], "enabled": True}
        },
        "projects": {
            key: {"name": "同名", "enabled": True, "members": [leader, "private"], "leader": leader}
            for key, leader in [("one", "a"), ("two", "b"), ("three", "a")]
        },
    }
    path.write_text(json.dumps(data))
    app = create_app(
        ORIGIN,
        Provider(),
        {"subject": "member"},
        tmp_path,
        policy=Policy(path, Provider.issuer, lambda: 1),
        **options,
    )
    client = app.test_client()
    response = client.post("/auth/login", json={}, headers={"Origin": ORIGIN})
    assert client.get(response.json["location"]).location == "/login"
    return client, path, data


@pytest.mark.parametrize(("role", "visible"), [("leader", ["one"]), ("admin", ["one", "two"])])
def test_explicit_scope(tmp_path, role, visible):
    client, _, _ = setup(tmp_path, role)
    view = client.get("/api/access")
    assert [p["id"] for p in view.json["projects"]] == visible
    assert b"private" not in view.data
    assert client.get("/api/projects/one").json == {"id": "one", "name": "同名", "memberCount": 2}
    assert client.get("/api/projects/three").status_code == 403
    assert client.get("/api/projects/one?role=admin").status_code == 403
    if role == "leader":
        assert client.get("/api/projects/two").data == client.get("/api/projects/missing").data


@pytest.mark.parametrize("case", ["leader", "disabled", "expired", "invalid", "missing", "issuer"])
def test_grant_change_revokes_session(tmp_path, case):
    client, path, data = setup(tmp_path)
    assert client.get("/api/access").status_code == 200
    if case == "leader":
        data["projects"]["one"]["leader"] = "private"
    if case == "disabled":
        data["principals"]["subject"]["enabled"] = False
    if case == "expired":
        data["expires"] = 1
    if case == "issuer":
        data["issuer"] = "other"
    path.write_text("{" if case == "invalid" else json.dumps(data))
    if case == "missing":
        path.rename(tmp_path / "moved")
    assert client.get("/api/access").status_code == 403
    assert client.get("/auth/session").status_code == 401


def test_policy_rejects_duplicate_decoded_role(tmp_path):
    _, path, data = setup(tmp_path)
    raw = json.dumps(data).replace('"role":', r'"r\u006fle":"admin","role":', 1)
    assert json.loads(raw) == data
    path.write_text(raw)
    with pytest.raises(ValueError, match="duplicate key"):
        Policy(path, Provider.issuer, lambda: 1).resolve("subject")


@pytest.mark.parametrize("version", ["1.0", "2.0", None, 1])
def test_policy_version(tmp_path, version):
    client, path, data = setup(tmp_path)
    assert client.get("/api/access").status_code == 200
    path.write_text(json.dumps({**data, "schema_version": version}))
    assert client.get("/api/access").status_code == 403
    policy = Policy(path, Provider.issuer, lambda: 1)
    if version == "1.0":
        assert policy.resolve("subject").role == "leader"
    else:
        with pytest.raises(ValueError):
            policy.resolve("subject")


def test_access_poll_bound_to_original_login_without_ending_new_session(tmp_path):
    client, _, _ = setup(tmp_path)
    original = client.get("/auth/session").json["csrf"]
    headers = {"X-MADK-CSRF": original}
    assert client.get("/api/access", headers=headers).status_code == 200

    assert (
        client.post("/auth/logout", json={}, headers={**headers, "Origin": ORIGIN}).status_code
        == 200
    )
    login = client.post("/auth/login", json={}, headers={"Origin": ORIGIN})
    assert client.get(login.json["location"]).location == "/login"
    current = client.get("/auth/session").json["csrf"]
    assert current != original
    stale = client.get("/api/access", headers=headers)
    assert stale.status_code == 401
    assert stale.headers["Cache-Control"] == "no-store"
    assert original.encode() not in stale.data and current.encode() not in stale.data
    assert client.get("/auth/session").json["csrf"] == current
    fresh = client.get("/api/access", headers={"X-MADK-CSRF": current})
    assert fresh.json == client.get("/api/access").json
    assert fresh.status_code == 200


def test_access_poll_does_not_extend_idle_session(tmp_path):
    now = [0]
    client, _, _ = setup(tmp_path, clock=lambda: now[0])
    headers = {"X-MADK-CSRF": client.get("/auth/session").json["csrf"]}
    now[0] = 899
    assert client.get("/api/access", headers=headers).status_code == 200
    now[0] = 900
    assert client.get("/api/access", headers=headers).status_code == 401
