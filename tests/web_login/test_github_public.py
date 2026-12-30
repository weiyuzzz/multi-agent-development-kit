import json

import pytest

from madk_core.web_login.github_public import collect, refresh
from madk_core.web_login.registry import Registry

from .test_access_scope import setup
from .test_account_api import headers
from .test_registry import CREATE

REPO = "example/product"


def item(n):
    return {
        "number": n,
        "state": "open",
        "title": f"item {n}",
        "repository_url": "https://api.github.com/repos/" + REPO,
        "labels": [{"name": "priority:P2"}],
        "body": "not retained",
    }


def test_pages_and_rejection():
    page = [item(i) for i in range(1, 101)]
    snapshot = collect(REPO, lambda repo, n: page if n == 1 else [item(101)])
    assert len(snapshot["issues"]) == 101
    assert "body" not in snapshot["issues"][0]
    with pytest.raises(ValueError):
        collect(REPO, lambda *_: page)
    with pytest.raises(ValueError):
        collect(REPO, lambda *_: [{**item(1), "repository_url": "other"}])


def test_snapshot_lifecycle(tmp_path):
    registry = Registry(tmp_path)
    registry.change({**CREATE, "repos": [REPO]}, "owner")
    client, _, _ = setup(tmp_path, "admin", journal=registry.accounts)
    project = CREATE["project"]
    url = "/api/intake/" + project
    rows = [item(1), {**item(2), "pull_request": {}}]

    def read(*_):
        return rows

    assert refresh(tmp_path, project, REPO, read) == (1, 1)
    preview = client.get(url).json
    assert preview["issues"][0]["priority"] == "P2"
    assert preview["github"]["pulls"][0]["ref"] == REPO + "#2"
    assert "planning" not in preview["github"]["pulls"][0]
    path = tmp_path / "issues.json"
    before = path.read_bytes()
    with pytest.raises(ValueError):
        refresh(tmp_path, project, "other/repo", read)
    with pytest.raises(ValueError):
        refresh(tmp_path, project, REPO, lambda *_: [item(1), item(1)])
    assert path.read_bytes() == before

    def submit():
        return client.post(
            url,
            headers=headers(client),
            json={"action": "import", "ref": None, "digest": preview["digest"]},
        )

    assert submit().status_code == 200

    def task():
        return client.get("/api/tasks").json["projects"][0]

    assert task()["github"] == preview["github"]
    assert (
        json.loads((tmp_path / "imports.jsonl").read_bytes())["payload"]["github"]
        == preview["github"]
    )
    rows[1]["title"] = "changed"
    refresh(tmp_path, project, REPO, read)
    assert task()["state"] == "stale" and "github" not in task()
    assert submit().status_code == 409
    path.write_text(json.dumps({project: []}))
    with pytest.raises(ValueError):
        refresh(tmp_path, project, REPO, read)


def test_refresh_during_change_and_empty_snapshot(tmp_path):
    registry = Registry(tmp_path)
    registry.change({**CREATE, "repos": [REPO]}, "owner")
    project = CREATE["project"]
    path = tmp_path / "issues.json"

    def concurrent_edit(*_):
        path.write_text("{}")
        return [item(1)]

    with pytest.raises(ValueError, match="local state changed"):
        refresh(tmp_path, project, REPO, concurrent_edit)
    assert path.read_bytes() == b"{}"
    assert refresh(tmp_path, project, REPO, lambda *_: []) == (0, 0)
    client, _, _ = setup(tmp_path, "admin", journal=registry.accounts)
    url = "/api/intake/" + project
    preview = client.get(url).json
    assert preview["issues"] == preview["github"]["pulls"] == []
    assert (
        client.post(
            url,
            headers=headers(client),
            json={"action": "import", "ref": None, "digest": preview["digest"]},
        ).status_code
        == 200
    )
    assert client.get("/api/tasks").json["projects"][0]["state"] == "imported"
