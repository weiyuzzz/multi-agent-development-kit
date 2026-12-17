import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import jsonschema
import pytest

from madk_core.errors import ConflictError
from madk_core.web_login.account_pool import AccountPool
from madk_core.web_login.accounts import AccountJournal

from .test_access_scope import setup
from .test_account_api import ADD, URL, command, headers
from .test_registry import CREATE, write

POOL = URL + "/pool"
BIND = {
    "account_id": "sample",
    "action": "bind",
    "version": 0,
    "accounts_version": 1,
    "location": "local",
    "device": "pc-1",
}
QUOTA = {
    "account_id": "sample",
    "action": "quota",
    "version": 1,
    "accounts_version": 1,
    "weekly": None,
    "five_hour": 0,
}


def admin(tmp_path):
    journal = AccountJournal(tmp_path)
    journal.change(ADD, "owner")
    return setup(tmp_path, "admin", journal=journal)[0]


def test_inventory(tmp_path):
    client = admin(tmp_path)
    auth = headers(client)
    assert client.post(POOL, json=BIND).status_code == 403
    assert client.post(POOL, json=BIND, headers=auth).status_code == 200
    assert client.post(POOL, json=BIND, headers=auth).status_code == 409
    assert client.post(POOL, json=QUOTA, headers=auth).status_code == 200
    assert write(client, CREATE).status_code == 200
    assert (
        write(
            client,
            {"action": "add", "project": "alpha", "agent": "a", "account": "sample", "version": 1},
        ).status_code
        == 200
    )

    def profile():
        return client.get(URL).json["pool"]["profiles"]["sample"]

    assert profile()["roles"][0]["role"] == "Worker"
    assert (
        write(
            client, {"action": "leader", "project": "alpha", "agent": "a", "version": 2}
        ).status_code
        == 200
    )
    row = profile()
    assert row["roles"][0]["role"] == "Leader"
    assert row["quota"]["freshness"] == "fresh"
    assert row["quota"]["five_hour"] == 0 and row["quota"]["weekly"] is None
    assert row["binding"]["device"] == "pc-1"
    assert client.post(URL, json=command("suspend", 1), headers=auth).status_code == 200
    assert (
        client.post(
            POOL, json={**BIND, "device": "pc-2", "version": 2, "accounts_version": 2}, headers=auth
        ).status_code
        == 409
    )
    unbind = {"action": "unbind", "account_id": "sample", "version": 2, "accounts_version": 2}
    assert client.post(POOL, json=unbind, headers=auth).status_code == 200
    assert "binding" not in profile() and profile()["quota"]["five_hour"] == 0
    schema = json.loads(Path("schemas/web-access/account-pool-command.schema.json").read_bytes())
    for c in (BIND, QUOTA, unbind):
        jsonschema.validate(c, schema)
    assert AccountPool(tmp_path).load()[1][-1]["action"] == "unbind"


@pytest.mark.parametrize(
    "bad",
    [
        {"device": "bad path"},
        {"location": "other"},
        {"extra": 1},
        {"version": True},
        {"action": "quota", "weekly": -1, "five_hour": 0},
    ],
)
def test_invalid(tmp_path, bad):
    client = admin(tmp_path)
    assert client.post(POOL, json={**BIND, **bad}, headers=headers(client)).status_code == 400
    for value in (True, 101, -1, "5"):
        assert (
            client.post(POOL, json={**QUOTA, "weekly": value}, headers=headers(client)).status_code
            == 400
        )


@pytest.mark.parametrize("role", ["leader", "worker"])
def test_roles(tmp_path, role):
    client = setup(tmp_path, role, journal=AccountJournal(tmp_path))[0]
    assert client.get(URL).status_code == 403
    assert client.post(POOL, json=BIND, headers=headers(client)).status_code == 403


def test_concurrent_and_shared_device(tmp_path):
    journal = AccountJournal(tmp_path)
    journal.change(ADD, "owner")

    def save(_):
        try:
            return AccountPool(tmp_path).change(BIND, "owner", journal.read())["version"]
        except ConflictError:
            return 0

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(save, range(2))) == [0, 1]
    journal.change(
        {**ADD, "version": 1, "account_id": "next", "platform_account_id": "another"}, "owner"
    )
    second = {**BIND, "account_id": "next", "version": 1, "accounts_version": 2}
    with pytest.raises(ConflictError):
        AccountPool(tmp_path).change({**second, "location": "cloud"}, "owner", journal.read())
    assert AccountPool(tmp_path).change(second, "owner", journal.read())["version"] == 2
