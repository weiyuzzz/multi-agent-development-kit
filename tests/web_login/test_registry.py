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
