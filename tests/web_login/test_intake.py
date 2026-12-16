import json

import pytest

from madk_core.web_login.accounts import AccountJournal
from madk_core.web_login.intake import normalize
from madk_core.web_login.registry import Registry

from .test_access_scope import setup
from .test_account_api import ADD, headers
from .test_registry import CREATE, member

ROW = {
    "ref": "Org/web#7",
    "labels": ["priority:P3", "type:bug"],
    "title": "核对",
    "points": 3,
    "priority": None,
}
OTHER = {**ROW, "ref": "org/core#7", "labels": ["type:bug"], "points": None}
URL = "/api/intake/alpha"


def test_intake(tmp_path):
    journal = AccountJournal(tmp_path)
    client, _, _ = setup(tmp_path, "admin", journal=journal)
    journal.change(ADD, "a")
    registry = Registry(tmp_path)
    for c in [CREATE, member("add", "worker", 1), member("leader", "worker", 2)]:
        registry.change(c, "a")
    path = tmp_path / "issues.json"
    path.write_text(json.dumps({"alpha": [ROW, OTHER]}))
    preview = client.get(URL).json
    first, second = preview["issues"]
    assert first["priority"] == "P3" and first["suggestion"] is None
    assert second["priority"] is None and second["suggestion"] == "P1"
    assert first["points"] == 3 and second["points"] is None

    def post(action, ref=None):
        return client.post(
            URL,
            json={"action": action, "digest": preview["digest"], "ref": ref},
            headers=headers(client),
        )

    assert post("confirm", first["ref"]).status_code == 409
    assert post("import").status_code == 200
    assert post("confirm", second["ref"]).status_code == 409
    path.write_text(json.dumps({"alpha": [ROW]}))
    assert post("confirm", first["ref"]).status_code == 409
    path.write_text(json.dumps({"alpha": [ROW, OTHER]}))
    result = post("confirm", first["ref"])
    assert result.status_code == 200
    assert post("confirm", first["ref"]).status_code == 409
    assert client.get(URL).json["records"][1]["event"] == result.json["event"]
    assert registry.load()[1][-1]["version"] == 3
    leader, _, _ = setup(tmp_path, journal=journal)
    assert leader.get(URL).status_code == 403


@pytest.mark.parametrize(
    "rows", [[ROW, ROW], [{**ROW, "priority": "P0"}], [OTHER], [{**ROW, "points": True}]]
)
def test_invalid(rows):
    with pytest.raises(ValueError):
        normalize(rows, ["org/web"])
