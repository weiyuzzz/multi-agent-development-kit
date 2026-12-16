import json

import pytest

from madk_core.web_login.accounts import AccountJournal

from .test_access_scope import ORIGIN, setup
from .test_account_api import headers

URL = "/api/access-log"


def login(client):
    result = client.post("/auth/login", json={}, headers={"Origin": ORIGIN})
    return client.get(result.json["location"]).location


def test_audit(tmp_path):
    journal = AccountJournal(tmp_path)
    client, path, data = setup(tmp_path, "admin", journal=journal)
    data["principals"]["other"] = {"actor": "b", "role": "leader", "enabled": True, "projects": []}
    path.write_text(json.dumps(data))
    assert client.get(URL).status_code == 403
    assert login(client) == "/login"
    app = client.application
    other = app.test_client()
    assert (
        client.post(
            URL, headers=headers(client), json={"action": "revoke", "target": "a"}
        ).status_code
        == 403
    )
    assert client.get("/api/projects/secret-input").status_code == 403
    for action in ("revoke", "restore"):
        r = client.post(URL, headers=headers(client), json={"action": action, "target": "b"})
        assert r.status_code == 200
        assert client.get(URL).json["records"][0]["id"] == r.json["event"]
    assert other.get(URL).status_code == 401
    records = client.get(URL)
    assert b"secret-input" not in records.data and b"subject" not in records.data
    assert headers(client)["X-MADK-CSRF"].encode() not in records.data
    assert any(r["operation"] == "authorization_changed" for r in records.json["records"])


@pytest.mark.parametrize("expiry", [True, False])
def test_recovery(tmp_path, expiry):
    client, path, data = setup(tmp_path, "leader", journal=AccountJournal(tmp_path))
    assert client.get(URL).status_code == 403
    saved = path.read_bytes()
    if expiry:
        data["expires"] = 0
    else:
        data["principals"]["subject"]["enabled"] = False
    path.write_text(json.dumps(data))
    assert client.get("/api/access").status_code == 403
    path.write_bytes(saved)
    assert client.get("/api/access").status_code == 401
    assert login(client) == "/login"
    assert client.get("/api/access").status_code == 200


def test_revoke_all_browsers_and_restore(tmp_path):
    from madk_core.web_login import create_app
    from madk_core.web_login.access import Policy

    from .test_access_scope import Provider

    _, path, data = setup(tmp_path, "admin")
    data["principals"]["second"] = {"actor": "b", "role": "leader", "enabled": True, "projects": []}
    path.write_text(json.dumps(data))
    provider = Provider()
    app = create_app(
        ORIGIN,
        provider,
        {"subject": "owner", "second": "operator"},
        tmp_path,
        policy=Policy(path, Provider.issuer, lambda: 1),
        journal=AccountJournal(tmp_path),
    )
    admin, one, two = [app.test_client() for _ in range(3)]
    assert login(admin) == "/login"
    provider.identify = lambda *_: "second"
    assert login(one) == login(two) == "/login"
    assert one.get("/api/access").status_code == 200

    def change(action):
        return admin.post(URL, headers=headers(admin), json={"action": action, "target": "b"})

    assert change("revoke").status_code == 200
    assert one.get("/api/access").status_code == 401
    assert login(one) == "/login?failed=1"
    assert change("restore").status_code == 200
    assert two.get("/api/access").status_code == 401
    assert login(one) == "/login"
    assert one.get("/api/access").status_code == 200
