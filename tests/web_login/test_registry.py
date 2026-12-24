from concurrent.futures import ThreadPoolExecutor

import pytest

from madk_core.errors import ConflictError
from madk_core.web_login.accounts import AccountJournal
from madk_core.web_login.registry import Registry

from .test_access_scope import setup
from .test_account_api import headers

URL = "/api/registry"
CREATE = {
    "action": "create",
    "project": "alpha",
    "version": 0,
    "name": "示例",
    "repos": ["Org/web", "org/core"],
}


def write(client, data):
    return client.post(URL, json=data, headers=headers(client))


def test_registry(tmp_path):
    journal = AccountJournal(tmp_path)
    client, _, _ = setup(tmp_path, "admin", journal=journal)
    assert write(client, CREATE).status_code == 200
    for repo in ["web", "core"]:
        assert (
            client.get(URL + "/alpha/issues/Org/" + repo + "/7").json["issue_ref"]
            == "org/" + repo + "#7"
        )
    assert client.get(URL + "/alpha/issues/Org/other/7").status_code == 404
    assert write(client, CREATE).status_code == 409
    assert (
        write(client, dict(CREATE, action="configure", version=1, repos=["org/server"])).status_code
        == 200
    )
    assert client.get(URL + "/alpha/issues/Org/web/7").status_code == 404
    assert Registry(tmp_path).load()[0]["alpha"]["repos"] == ["org/server"]
    assert client.get(URL).json["audit"][0]["before"]["repos"] == ["org/web", "org/core"]
    leader, _, _ = setup(tmp_path, journal=journal)
    assert leader.get(URL).status_code == write(leader, CREATE).status_code == 403


@pytest.mark.parametrize(
    "bad",
    [
        {"repos": []},
        {"repos": ["org/x", "Org/X"]},
        {"repos": ["../x"]},
        {"version": True},
        {"actor": "admin"},
    ],
)
def test_invalid(tmp_path, bad):
    client, _, _ = setup(tmp_path, "admin", journal=AccountJournal(tmp_path))
    assert write(client, dict(CREATE, **bad)).status_code == 400
    assert client.get(URL).json["version"] == 0


def test_concurrent(tmp_path):
    def create(i):
        try:
            return Registry(tmp_path).change(dict(CREATE, name=str(i)), "a")["version"]
        except ConflictError:
            return 0

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(create, range(2))) == [0, 1]


def member(action, agent, version):
    data = {"action": action, "agent": agent, "version": version, "project": "alpha"}
    if action == "add":
        data["account"] = "sample"
    return data


def test_handover(tmp_path):
    from .test_account_api import ADD, command

    journal = AccountJournal(tmp_path)
    client, _, _ = setup(tmp_path, "admin", journal=journal)
    journal.change(ADD, "admin")
    assert write(client, CREATE).status_code == 200
    for i, agent in enumerate(["alice", "bob", "carol"], 1):
        assert write(client, member("add", agent, i)).status_code == 200
    assert write(client, member("leader", "alice", 4)).status_code == 200
    assert write(client, member("remove", "alice", 5)).status_code == 409

    def swap(agent):
        try:
            return Registry(tmp_path).change(member("leader", agent, 5), "admin")["version"]
        except ConflictError:
            return 0

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(swap, ["bob", "carol"])) == [0, 6]
    data = client.get(URL).json
    assert data["accounts"] == [
        {
            "account_id": "sample",
            "username": "显示名称",
            "status": "active",
            "credential": "unknown",
        }
    ]
    assert data["audit"][0]["before"]["leader"] == "alice"
    assert data["audit"][0]["after"]["leader"] in ("bob", "carol")
    assert data["audit"][1]["after"]["leader"] == "alice"
    journal.change(command("suspend", 1), "admin")
    assert write(client, member("leader", "alice", 6)).status_code == 409
    assert write(client, member("add", "other", 6)).status_code == 409
    assert write(client, member("remove", "alice", 6)).status_code == 200
    leader, _, _ = setup(tmp_path, journal=journal)
    assert write(leader, member("add", "other", 7)).status_code == 403


def test_membership_blocks_retirement(tmp_path, monkeypatch):
    from .test_account_api import ADD, command

    journal = AccountJournal(tmp_path)
    client, _, _ = setup(tmp_path, "admin", journal=journal)
    journal.change(ADD, "admin")
    write(client, CREATE)
    write(client, member("add", "alice", 1))
    monkeypatch.setattr(journal, "_clear", lambda *_: True)
    journal.change(command("suspend", 1), "admin")
    journal.change(command("finalize", 2), "admin")

    def retire():
        return client.post("/api/accounts", json=command("retire", 3), headers=headers(client))

    assert retire().status_code == 409
    assert write(client, member("remove", "alice", 2)).status_code == 200
    assert retire().status_code == 200
