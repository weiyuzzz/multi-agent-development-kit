import json
from typing import ClassVar

import pytest

from madk_core.web_login import github_app
from madk_core.web_login.accounts import AccountJournal
from madk_core.web_login.github_public import APP_VERSION

from .test_access_scope import setup
from .test_account_api import headers
from .test_github_public import REPO, item

URL = "/api/github-import/demo"


class Reader:
    projects: ClassVar = {"demo": (REPO, 21)}
    disabled = False

    def snapshot(self, project):
        if self.disabled:
            raise ValueError
        return {
            "schema_version": APP_VERSION,
            "repository_id": 21,
            "installation_id": 12,
            "repo": REPO,
            "observed": 123,
            "issues": [],
            "pulls": [],
        }


def test_app_import(tmp_path):
    reader = Reader()
    options = {"journal": AccountJournal(tmp_path), "github_reader": reader}
    leader, _, _ = setup(tmp_path, **options)
    assert leader.post(URL, json=0, headers=headers(leader)).status_code == 403
    client, _, _ = setup(tmp_path, "admin", **options)
    auth = headers(client)
    assert client.get("/api/registry").json["githubSources"] == {"demo": REPO}
    assert client.post(URL, json=0).status_code == 403
    assert client.post(URL + "2", json=0, headers=auth).status_code == 404
    assert client.post(URL, json=0, headers=auth).json["issues"] == 0
    assert client.post(URL, json=0, headers=auth).status_code == 409
    assert client.post(URL, json=1, headers=auth).status_code == 200
    preview = client.get("/api/intake/demo").json
    assert preview["github"]["repository_id"] == 21
    command = {"action": "import", "digest": preview["digest"], "ref": None}
    assert client.post("/api/intake/demo", json=command, headers=auth).status_code == 200
    assert client.get("/api/tasks").json["projects"][0]["github"] == preview["github"]
    before = (tmp_path / "issues.json").read_bytes()
    reader.disabled = True
    assert client.post(URL, json=1, headers=auth).status_code == 503
    assert (tmp_path / "issues.json").read_bytes() == before


def test_revoke_during_refresh(tmp_path):
    reader = Reader()
    client, policy, data = setup(
        tmp_path, "admin", journal=AccountJournal(tmp_path), github_reader=reader
    )

    def revoked(project):
        data["principals"]["subject"]["enabled"] = False
        policy.write_text(json.dumps(data))
        return Reader().snapshot(project)

    reader.snapshot = revoked
    assert client.post(URL, json=0, headers=headers(client)).status_code == 403
    assert not (tmp_path / "projects.jsonl").exists()


@pytest.mark.parametrize("case", ["ok", "suspended", "write", "all", "renamed", "wrong_id"])
def test_installation_scope(monkeypatch, case):
    grant = {
        "app_id": 1,
        "id": 12,
        "account": {"id": 9},
        "repository_selection": "selected",
        "permissions": github_app.READ,
        "suspended_at": None,
    }
    row = {"id": 21, "full_name": REPO, "owner": {"id": 9}}
    if case == "suspended":
        grant["suspended_at"] = "now"
    if case == "write":
        grant["permissions"] = {**github_app.READ, "issues": "write"}
    if case == "all":
        grant["repository_selection"] = "all"
    if case == "renamed":
        row["full_name"] = "example/new"
    if case == "wrong_id":
        row["id"] = 22

    def call(session, method, path, *args, **kwargs):
        if path == "/app/installations/12":
            return grant
        if path == "/installation/repositories":
            return {"total_count": 1, "repositories": [row]}
        assert path == "/app/installations/12/access_tokens"
        assert kwargs["json"] == {"repository_ids": [21], "permissions": github_app.READ}
        return {"permissions": github_app.READ, "token": "fixture"}

    monkeypatch.setattr(github_app, "call", call)
    monkeypatch.setattr(github_app.jwt, "encode", lambda *a, **kw: "fixture")
    monkeypatch.setattr(github_app, "fetch", lambda *_: [item(1)])
    monkeypatch.setattr(github_app.requests.Session, "delete", lambda *a, **kw: Dummy())

    class Dummy:
        def raise_for_status(self):
            pass

    reader = github_app.Installation(1, 12, 9, Reader.projects, lambda: None)
    if case == "ok":
        assert reader.snapshot("demo")["issues"][0]["title"] == "item 1"
    else:
        with pytest.raises(ValueError):
            reader.snapshot("demo")
