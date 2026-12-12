import json
from pathlib import Path
from types import SimpleNamespace

import jsonschema
import pytest
from test_github_adapter import PROJECT_REPOSITORY, FakeGitHubClient, agent_registry

from madk_core import device
from madk_core.cli import main
from madk_core.errors import NotFoundError, PolicyViolation
from madk_core.github_adapter import GitHubProjectAdapter
from madk_core.github_client import GitHubApiError, GitHubConflictError, GitHubFile
from madk_core.identity import validate_agents_registry


class Vault:
    def __init__(self):
        self.entries = {}

    def get_password(self, service, key):
        return self.entries.get((service, key))

    def set_password(self, service, key, value):
        self.entries[service, key] = value


KEY = PROJECT_REPOSITORY, device.REGISTRY


@pytest.fixture
def fixture(monkeypatch):
    client = FakeGitHubClient()
    vault = Vault()
    registry = agent_registry()
    agent = registry["agents"][1]
    agent.pop("credential_sha256")
    agent["status"] = "pending"
    client.files[KEY] = GitHubFile(json.dumps(registry), "first")
    monkeypatch.setattr(device, "native_store", lambda: vault)
    monkeypatch.setattr("madk_core.github_cli.GhClient", lambda **kw: client)
    return client, vault, GitHubProjectAdapter(client, PROJECT_REPOSITORY)


def enroll():
    return main(
        ["github", "enroll", "--project-repository", PROJECT_REPOSITORY, "--agent-id", "worker-a"]
    )


def test_enroll_and_reuse(fixture, capsys):
    client, vault, adapter = fixture
    schema = json.loads(
        (Path(__file__).parents[1] / "schemas/project-agents.schema.json").read_text()
    )
    jsonschema.validate(adapter.load_agents_registry(), schema)
    assert enroll() == 0
    assert enroll() == 0
    assert client.put_count == 1
    assert len(vault.entries) == 1
    assert (
        main(
            ["github", "whoami", "--device", "worker-a", "--project-repository", PROJECT_REPOSITORY]
        )
        == 0
    )
    secret = next(iter(vault.entries.values()))
    output = capsys.readouterr()
    assert secret not in output.out + output.err + client.files[KEY].content
    jsonschema.validate(adapter.load_agents_registry(), schema)
    assert (
        main(
            [
                "github",
                "register-session",
                "--device",
                "worker-a",
                "--project-repository",
                PROJECT_REPOSITORY,
                "--session-id",
                "session-device",
            ]
        )
        == 0
    )
    vault.entries.clear()
    count = client.put_count
    assert enroll() == 2
    assert not vault.entries and client.put_count == count


@pytest.mark.parametrize("case", ["wrong", "disabled", "absent", "yaml", "vault", "public"])
def test_reject(fixture, case, monkeypatch, capsys):
    client, vault, adapter = fixture
    if case == "wrong":
        client.authenticated_user["id"] = 123
    elif case == "absent":
        registry = adapter.load_agents_registry()
        registry["agents"].pop(1)
        client.files[KEY] = GitHubFile(json.dumps(registry), "missing")
    elif case == "disabled":
        registry = agent_registry()
        registry["agents"][1]["status"] = "disabled"
        client.files[KEY] = GitHubFile(json.dumps(registry), "disabled")
    elif case == "yaml":
        client.files[PROJECT_REPOSITORY, ".madk/agents.yml"] = client.files[KEY]
    elif case == "public":
        monkeypatch.setattr(client, "get_json", lambda *_: {"private": False})
    else:

        def fail(*args):
            raise RuntimeError("confidential")

        monkeypatch.setattr(vault, "set_password", fail)
    assert enroll() == 2
    assert not vault.entries and client.put_count == 0
    assert "confidential" not in capsys.readouterr().err


def test_concurrent_binding_change(fixture, monkeypatch):
    client, _, adapter = fixture

    def race(*args, **kw):
        registry = adapter.load_agents_registry()
        registry["agents"][1]["account_id"] = "new-account"
        client.files[KEY] = GitHubFile(json.dumps(registry), "raced")
        raise GitHubConflictError("race", status_code=409, path="registry")

    monkeypatch.setattr(client, "put_contents", race)
    assert enroll() == 2
    assert adapter.load_agents_registry()["agents"][1]["status"] == "pending"


def test_uncertain_write(fixture, monkeypatch):
    client, _, adapter = fixture
    put = client.put_contents

    def lost(*args, **kw):
        put(*args, **kw)
        raise GitHubApiError("timeout")

    monkeypatch.setattr(client, "put_contents", lost)
    assert enroll() == 2
    assert enroll() == 0
    assert client.put_count == 1
    agent = adapter.load_agents_registry()
    agent["agents"][1]["status"] = "pending"
    assert validate_agents_registry(agent)


def test_gh_transport(monkeypatch):
    def request(args, **kwargs):
        assert "--hostname" in args and "github.com" in args
        if "--input" in args:
            assert "message" not in str(args)
            assert json.loads(kwargs["input"]) == {"message": "ok"}
            return SimpleNamespace(
                stdout=b'HTTP/2.0 201 Created\r\nX: value\r\n\r\n{"id": 1}', returncode=0
            )
        return SimpleNamespace(stdout=b"HTTP/2.0 404 Not Found\n\n{}", returncode=1)

    monkeypatch.setattr(device.subprocess, "run", request)
    client = device.GhClient()
    assert client.post_json("/repos/org/name/issues", {"message": "ok"}) == {"id": 1}
    with pytest.raises(NotFoundError):
        client.get_json("/missing")
    with pytest.raises(PolicyViolation):
        client.get_json("//example.org")
