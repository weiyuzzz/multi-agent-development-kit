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


@pytest.mark.parametrize(
    "title,labels,proposed,points,basis",
    [
        ("[Web] fix: dates", [], ["type:bug", "area:web"], 3, "module"),
        ("[Leader] docs: typo", [], ["type:docs", "area:leader"], 1, "docs"),
        ("feat(Registry): import", [], ["type:feature", "area:registry"], 3, "module"),
        ("[Worker] details", ["bug"], ["type:bug", "area:worker"], 3, "module"),
        ("[Web] fix: issue", ["type:test", "area:registry"], [], 3, "module"),
        ("tests", ["type:test", "area:web", "area:worker"], [], 5, "integration"),
        ("双机交接", ["type:test", "needs:device"], [], 8, "environments"),
        ("[Web] fix: title", ["deferred"], [], None, "inactive"),
        ("[Web] fix: title", ["superseded"], [], None, "inactive"),
        ("[Web] fix: title", ["enhancement"], ["area:web"], None, "review"),
        ("prefix: fix things", [], [], None, "review"),
        ("[Web] feat(worker): name", [], ["type:feature"], None, "review"),
        ("cross-platform", ["type:test"], [], 8, "environments"),
        ("[Worker] fix: flow", ["TYPE:BUG", "Area:Web", "needs:device"], [], None, "review"),
        ("fix: title", ["type:bug", "type:docs", "area:web"], [], None, "review"),
        ("[Web] fix: title", ["points:5"], ["type:bug", "area:web"], None, "review"),
        ("epic", ["type:epic", "area:web"], [], None, "split"),
    ],
)
def test_planning_reference(tmp_path, title, labels, proposed, points, basis):
    registry = Registry(tmp_path)
    registry.change(CREATE, "a")
    client, _, _ = setup(tmp_path, "admin", journal=registry.accounts)
    row = {**OTHER, "title": title, "labels": labels}
    source = tmp_path / "issues.json"
    source.write_text(json.dumps({"alpha": [row]}))
    issue = client.get(URL).json["issues"][0]
    assert issue["planning"] == {"labels": proposed, "points": points, "basis": basis}
    assert issue["points"] is issue["priority"] is None
    assert issue["labels"] == labels
    assert json.loads(source.read_bytes()) == {"alpha": [row]}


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
    assert first["planning"] == {"labels": [], "points": None, "basis": "provided"}
    from madk_core.web_login.intake import preview as canonical_preview

    projects, history = registry.load()
    original = canonical_preview(path, projects["alpha"], history)
    assert preview["digest"] == original[3]
    assert all("planning" not in i for i in original[1])

    def post(action, ref=None):
        return client.post(
            URL,
            json={"action": action, "digest": preview["digest"], "ref": ref},
            headers=headers(client),
        )

    assert post("confirm", first["ref"]).status_code == 409
    assert post("import").status_code == 200
    assert client.get("/api/tasks").json["projects"][0]["issues"] == preview["issues"]
    assert json.loads((tmp_path / "imports.jsonl").read_bytes())["payload"]["issues"] == [
        ROW,
        OTHER,
    ]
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
