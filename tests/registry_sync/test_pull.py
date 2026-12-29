import json
from pathlib import Path
from types import SimpleNamespace

import jsonschema
import pytest

from madk_core.errors import NotFoundError
from madk_core.registry_sync import RegistrySync
from madk_core.registry_sync.pull import sweep

ROOT = Path(__file__).resolve().parents[2]
ALPHA = ("alpha", "org/alpha", "10")
BETA = ("beta", "org/beta", "11")


class ReadOnly:
    def __init__(self):
        self.data = {
            name: (ROOT / f"docs/registry-sync/fixtures/{name}.jsonl").read_text().splitlines()
            for name in ("alpha", "beta")
        }
        self.user = 99
        self.private = True
        self.moved = False
        self.reads = 0
        self.offline = False

    def get_json(self, path):
        if path == "/user":
            return {"id": self.user}
        if path.endswith("/commits/HEAD"):
            self.reads += 1
            return {"sha": ("b" if self.moved and self.reads > 1 else "a") * 40}
        assert path in ("/repos/org/alpha", "/repos/org/beta")
        return {
            "id": 10 if path.endswith("alpha") else 11,
            "private": self.private,
            "visibility": "private",
            "full_name": path.removeprefix("/repos/"),
        }

    def get_contents(self, repo, path, *, ref):
        assert ref == "a" * 40
        name = repo.split("/")[1]
        if name == "alpha" and self.offline:
            raise OSError("private failure")
        if path == ".madk/project.json":
            config = json.loads((ROOT / "examples/leader/project.json").read_text())
            return SimpleNamespace(content=json.dumps(dict(config, project_id=name)))
        if path == ".madk/events/events.jsonl":
            return SimpleNamespace(content="\n".join(self.data[name]) + "\n")
        raise NotFoundError("missing")


def test_offline_replay_and_catchup(tmp_path):
    client = ReadOnly()
    sync = RegistrySync(tmp_path)
    alpha = client.data["alpha"]
    client.data["alpha"] = alpha[:5]
    before = sweep(sync, client, 99, [ALPHA, BETA])
    assert before["projects"][0]["status"] == "imported"
    assert before == sweep(sync, client, 99, [ALPHA, BETA])
    assert "org/" not in json.dumps(before)
    jsonschema.validate(
        before, json.loads((ROOT / "schemas/registry-pull.schema.json").read_text())
    )
    client.offline = True
    result = sweep(sync, client, 99, [ALPHA, BETA])
    assert [p["status"] for p in result["projects"]] == ["unavailable", "imported"]
    assert sync.report("alpha")["usage"]["active_usage"][0]["lease_id"] == "alpha-lease"
    client.data["alpha"] = alpha
    client.offline = False
    sync = RegistrySync(tmp_path)
    after = sweep(sync, client, 99, [ALPHA])
    assert after["projects"][0]["events"] == 7
    assert sync.report("alpha")["sync"]["cursor"] == 7
    assert len(sync.report("alpha")["usage"]["active_usage"]) == 1
    assert after == sweep(sync, client, 99, [ALPHA])


@pytest.mark.parametrize(
    "problem",
    ["identity", "visibility", "drift", "wrong_project", "wrong_repo", "empty", "rewind", "fork"],
)
def test_fail_closed(tmp_path, problem):
    client = ReadOnly()
    sync = RegistrySync(tmp_path)
    sweep(sync, client, 99, [ALPHA])
    source = ALPHA
    if problem == "identity":
        client.user = 100
    elif problem == "visibility":
        client.private = False
    elif problem == "drift":
        client.reads = 0
        client.moved = True
    elif problem == "wrong_project":
        source = ("alpha", "org/beta", "11")
    elif problem == "wrong_repo":
        source = ("alpha", "org/alpha", "12")
    elif problem == "empty":
        client.data["alpha"] = []
    elif problem == "rewind":
        client.data["alpha"] = client.data["alpha"][:4]
    else:
        event = json.loads(client.data["alpha"][0])
        client.data["alpha"][0] = json.dumps(dict(event, event_id="wrong"))
    assert sweep(sync, client, 99, [source])["projects"][0]["status"] == "unavailable"
    report = sync.report("alpha")
    assert report["sync"]["status"] != "current"
    assert report["sync"]["cursor"] == 7
    assert len(report["usage"]["active_usage"]) == 1


def test_duplicate_or_missing_source(tmp_path):
    sync = RegistrySync(tmp_path)
    for sources in ([], [ALPHA, ALPHA], [ALPHA, ("beta", "ORG/alpha", "11")]):
        with pytest.raises(ValueError):
            sweep(sync, None, 99, sources)


def test_managed_assignment_needs_separate_review(tmp_path):
    client = ReadOnly()
    data = client.data["alpha"]
    data[2] = json.dumps(dict(json.loads(data[2]), event_type="assignment.created"))
    result = sweep(RegistrySync(tmp_path), client, 99, [ALPHA])
    assert result["authorization"] is False
    assert result["projects"][0]["status"] == "review_assignments"
