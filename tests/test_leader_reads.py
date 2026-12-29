"""Leader CLI reads one immutable project version at a time."""

from types import SimpleNamespace

import pytest

from madk_core.device import GhClient
from madk_core.errors import PolicyViolation
from madk_core.github_client import GitHubFile
from madk_core.github_snapshot import SnapshotClient
from madk_core.worker_host import flow

PROJECT = "org/control"


@pytest.mark.parametrize("action", ["cycle", "transfer", "decide", "review"])
def test_client_for_leader_command(monkeypatch, action):
    class Inspected(Exception):
        pass

    observed = []

    def inspect(adapter, name):
        observed.append(adapter.client)
        raise Inspected

    monkeypatch.setattr(flow.worker, "device_secret", inspect)
    args = SimpleNamespace(
        command="leader", action=action, project_repository=PROJECT, device="leader-c"
    )
    with pytest.raises(PolicyViolation, match="Inspected"):
        flow.run(args)
    (client,) = observed
    if action == "review":
        assert type(client) is GhClient
    else:
        assert isinstance(client, SnapshotClient)
        assert client.project == PROJECT


def test_transfer_report_reads_follow_revision_and_repository(monkeypatch):
    client = SnapshotClient(PROJECT)
    first, second = "1" * 40, "2" * 40
    path = ".madk/handoffs/report.json"
    calls = []

    def tree(url, **kwargs):
        sha = url.split("/")[-1]
        return {
            "truncated": False,
            "tree": [{"type": "blob", "mode": "100644", "path": path, "sha": sha}],
        }

    def read(self, repository, name, *, ref=None):
        calls.append((repository, ref))
        return GitHubFile(repository + ref, ref)

    monkeypatch.setattr(client, "get_json", tree)
    monkeypatch.setattr(GhClient, "get_contents", read)
    for repo, ref in [(PROJECT, first), (PROJECT, first), (PROJECT, second), ("org/other", first)]:
        assert client.get_contents(repo, path, ref=ref).content == repo + ref
    assert calls == [(PROJECT, first), (PROJECT, second), ("org/other", first)]
