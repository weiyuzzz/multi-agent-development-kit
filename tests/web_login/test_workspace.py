"""Cross-module checks with one signed-in browser per role and a shared registry."""

import json

import pytest

from madk_core.web_login import create_app
from madk_core.web_login.access import Policy
from madk_core.web_login.accounts import AccountJournal

from .test_access_scope import ORIGIN, Provider
from .test_account_api import ADD, command, headers
from .test_audit import login
from .test_intake import ROW, URL
from .test_registry import CREATE, member, write


@pytest.fixture
def team(tmp_path):
    path = tmp_path / "policy.json"
    provider = Provider()
    people = {"owner": "admin", "lead": "leader", "dev": "worker"}
    path.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "issuer": provider.issuer,
                "expires": 100,
                "principals": {
                    a: {"actor": a, "role": role, "enabled": True, "projects": ["alpha"]}
                    for a, role in people.items()
                },
                "projects": {
                    "alpha": {
                        "name": "原名",
                        "enabled": True,
                        "leader": "lead",
                        "members": ["lead", "dev"],
                    }
                },
            }
        )
    )
    journal = AccountJournal(tmp_path)
    app = create_app(
        ORIGIN,
        provider,
        people,
        tmp_path,
        policy=Policy(path, provider.issuer, lambda: 1),
        journal=journal,
    )
    clients = []
    for actor in people:
        provider.identify = lambda *_, actor=actor: actor
        client = app.test_client()
        assert login(client) == "/login"
        clients.append(client)
    admin = clients[0]
    journal.change(ADD, "owner")
    journal.change(
        {**ADD, "version": 1, "account_id": "second", "platform_account_id": "other"}, "owner"
    )
    for c in [
        CREATE,
        member("add", "lead", 1),
        {**member("add", "dev", 2), "account": "second"},
        member("leader", "lead", 3),
        {**CREATE, "version": 4, "project": "private", "name": "hidden"},
    ]:
        assert write(admin, c).status_code == 200
    (tmp_path / "issues.json").write_text(json.dumps({"alpha": [ROW]}))
    return clients


def scope(client):
    return client.get("/api/access").json["projects"]


def test_roles_and_handoff(team):
    admin, leader, worker = team
    assert scope(leader) == scope(worker) == [{"id": "alpha", "name": "示例", "memberCount": 2}]
    for c in (worker, leader):
        for route in [
            "/api/accounts",
            "/api/registry",
            "/api/access-log",
            URL,
            "/api/projects/private",
        ]:
            assert c.get(route).status_code == 403
    assert worker.get("/api/usage").status_code == worker.get("/api/tasks").status_code == 403
    assert leader.get("/api/usage").json["projects"][0]["project"] == "alpha"
    assert write(admin, member("leader", "dev", 5)).status_code == 200
    for c in (worker, leader):
        assert scope(c) == []
        assert c.get("/api/projects/alpha").status_code == 403
    assert (
        leader.get("/api/usage").json["projects"] == leader.get("/api/tasks").json["projects"] == []
    )


def test_removal_and_pause(team):
    admin, leader, worker = team
    assert write(admin, member("remove", "dev", 5)).status_code == 200
    assert scope(worker) == []
    assert scope(leader)[0]["memberCount"] == 1
    assert (
        admin.post("/api/accounts", json=command("suspend", 2), headers=headers(admin)).status_code
        == 200
    )
    assert scope(leader) == []


def test_current_import_only(team, tmp_path):
    admin, leader, _ = team

    def submit(action, ref):
        data = {"action": action, "ref": ref, "digest": admin.get(URL).json["digest"]}
        assert admin.post(URL, json=data, headers=headers(admin)).status_code == 200

    def task():
        response = leader.get("/api/tasks")
        assert b"hidden" not in response.data
        return response.json["projects"][0]

    assert task()["state"] == "empty"
    submit("import", None)
    submit("confirm", "org/web#7")
    assert task()["confirmed"] == "org/web#7"
    assert task()["issues"] == admin.get(URL).json["issues"]
    assert task()["issues"][0]["planning"]["basis"] == "provided"
    import time

    records = admin.get(URL).json["records"]
    for version, action in enumerate(["suspend", "finalize", "restore"], 2):
        if action == "finalize":
            report = {
                "event": admin.get("/api/accounts").json["audit"][0]["id"],
                "observed_at": int(time.time()),
                "account_id": "sample",
                "open_leases": [],
                "all_projects_checked": True,
            }
            (tmp_path / "clearance.json").write_text(json.dumps(report))
        response = admin.post("/api/accounts", json=command(action, version), headers=headers(admin))
        assert response.status_code == 200
        preview = admin.get(URL).json
        item = next(p for p in admin.get("/api/tasks").json["projects"] if p["id"] == "alpha")
        assert item["available"] is preview["active"] is (action == "restore")
        assert preview["records"] == records
        assert item["confirmed"] == records[-1]["ref"] == "org/web#7"
        if action != "restore":
            assert leader.get("/api/tasks").json["projects"] == []
    source = tmp_path / "issues.json"
    original = source.read_bytes()
    source.write_text(json.dumps({"alpha": [{**ROW, "title": "新标题"}]}))
    assert task()["state"] == "stale" and task()["issues"] == []
    submit("import", None)
    source.write_bytes(original)
    assert task()["confirmed"] is None and admin.get(URL).json["records"] == []
    source.write_text("{}")
    assert task()["state"] == "unavailable"


def test_admin_coverage(team, tmp_path):
    import time

    admin, leader, worker = team[:3]
    url = "/api/registry"
    for client in (leader, worker):
        assert client.get(url).status_code == 403

    def result():
        return admin.get(url).json["githubApp"]

    assert result() == {"state": "absent"}
    path = tmp_path / "app-coverage.json"
    now = int(time.time())
    rights = {"metadata": "read", "contents": "read", "issues": "write"}
    repos = {"Org/Web": rights, "private/other": rights}
    path.write_text(json.dumps({"observed": now, "repositories": repos}))
    assert result() == {
        "observed": now,
        "state": "observed",
        "repos": {"org/web": "match", "org/core": "missing"},
    }
    repos["org/core"] = {**rights, "contents": "write"}
    path.write_text(json.dumps({"observed": now, "repositories": repos}))
    assert result()["repos"]["org/core"] == "review"
    path.write_text(json.dumps({"observed": now - 3600, "repositories": repos}))
    assert result() == {"state": "stale"}
    repos["org/web"] = rights
    path.write_text(json.dumps({"observed": now, "repositories": repos}))
    assert result() == {"state": "invalid"}
    path.write_text("{")
    assert result() == {"state": "invalid"}
