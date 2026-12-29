"""Offline request accounting for the automatic Leader's final merge gate."""

import hashlib
import json
from collections import Counter
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_merge_gate import (
    CHECKPOINT_SHA,
    KEY,
    LEADER_CREDENTIAL,
    PROJECT_REPOSITORY,
    PULL,
    REPLY,
    project,  # noqa: F401
    ready,  # noqa: F401
)

from madk_core import auto_review
from madk_core import merge_gate as gate
from madk_core.device import GhClient
from madk_core.errors import PolicyViolation
from madk_core.github_client import GitHubFile
from madk_core.github_snapshot import SnapshotClient

HEAD = f"/repos/{PROJECT_REPOSITORY}/commits/HEAD"
PACKET = f".madk/assignments/{KEY}.json"


@pytest.fixture
def review(request, monkeypatch):
    adapter = request.getfixturevalue("ready")
    origin = adapter.client
    client = SnapshotClient(PROJECT_REPOSITORY)
    client.tip = "1" * 40
    client.calls = Counter()
    client.downloads = []

    def file(path):
        data = origin.get_contents(PROJECT_REPOSITORY, path).content
        return GitHubFile(data, hashlib.sha256(data.encode()).hexdigest())

    def get(path, *, params=None):
        client.calls[path] += 1
        if path == HEAD:
            return {"sha": client.tip}
        if path == f"/repos/{PROJECT_REPOSITORY}/git/trees/{client.tip}":
            return {
                "truncated": False,
                "tree": [
                    {"type": "blob", "mode": "100644", "path": name, "sha": file(name).sha}
                    for repo, name in origin.files
                    if repo == PROJECT_REPOSITORY
                ],
            }
        return origin.get_json(path, params=params)

    def read(self, repo, path, *, ref=None):
        assert repo == PROJECT_REPOSITORY
        client.downloads.append((path, ref))
        return file(path)

    monkeypatch.setattr(GhClient, "get_contents", read)
    client.get_json = get
    client._request = Mock(side_effect=AssertionError("Unexpected write or network call"))
    adapter.client = client
    return adapter, origin


def test_same_revision_reuses_files_but_rechecks_live_facts(review):
    adapter, _ = review
    client = adapter.client
    first = gate.merge_gate(adapter, LEADER_CREDENTIAL, KEY)
    cold = client.calls.copy()
    files = list(client.downloads)
    assert first["recommendation"] == "merge"
    assert gate.merge_gate(adapter, LEADER_CREDENTIAL, KEY) == first
    print(
        "HEAD per review", cold[HEAD], "downloads", len(files), len(client.downloads) - len(files)
    )
    assert cold[HEAD] == 2
    assert len(files) == len(set(files)) and files == client.downloads
    assert {ref for _, ref in files} == {client.tip}
    assert {PACKET, f".madk/deliveries/{KEY}.json"} <= {path for path, _ in files}
    for path in (
        HEAD,
        "/user",
        PULL,
        PULL + "/files",
        PULL.split("/pulls")[0] + "/issues/12/comments",
        PULL.split("/pulls")[0] + f"/commits/{CHECKPOINT_SHA}/check-runs",
    ):
        assert cold[path] > 0 and client.calls[path] == 2 * cold[path]
    assert adapter.project_branch is None
    client._request.assert_not_called()


@pytest.mark.parametrize("when", ["before", "after"])
def test_control_head_advances_during_read(review, when):
    adapter, _ = review
    client = adapter.client
    get = client.get_json

    def move(path, *, params=None):
        data = get(path, params=params)
        if path == PULL and client.calls[PULL] == (1 if when == "before" else 2):
            client.tip = "2" * 40
        return data

    client.get_json = move
    with pytest.raises(PolicyViolation, match="Project changed"):
        gate.merge_gate(adapter, LEADER_CREDENTIAL, KEY, True)
    assert gate.sys.stdin.readline.call_count == int(when == "after")
    client._request.assert_not_called()


def test_confirmation_rechecks_changed_delivery(review):
    adapter, origin = review
    client = adapter.client

    def replace():
        client.tip = "2" * 40
        path = f".madk/deliveries/{KEY}.json"
        data = json.loads(origin.files[PROJECT_REPOSITORY, path].content)
        data["branch"] = "other"
        origin.files[PROJECT_REPOSITORY, path] = GitHubFile(json.dumps(data), "new")
        return REPLY

    gate.sys.stdin.readline.side_effect = replace
    with pytest.raises(PolicyViolation, match="Invalid assignment"):
        gate.merge_gate(adapter, LEADER_CREDENTIAL, KEY, True)
    assert (f".madk/deliveries/{KEY}.json", "2" * 40) in client.downloads
    client._request.assert_not_called()


def test_automatic_finish_rejects_replaced_packet_even_with_matching_comment(review, monkeypatch):
    adapter, origin = review
    packet = json.loads(origin.files[PROJECT_REPOSITORY, PACKET].content)
    suite = Mock(return_value=[{"result": "1 passed"}])

    def swap():
        adapter.client.tip = "2" * 40
        changed = dict(packet, goal="Changed during review")
        origin.files[PROJECT_REPOSITORY, PACKET] = GitHubFile(json.dumps(changed), "new")
        for comment in origin.comments:
            comment["body"] = comment["body"].replace(packet["goal"], changed["goal"])
        return REPLY

    args = SimpleNamespace(spec={"business": origin.code_repository}, authorize=Mock(), timeout=60)
    record = {
        "passed": True,
        "assignment_id": KEY,
        "checkpoint": CHECKPOINT_SHA,
        "issue_ref": packet["issue_ref"],
        "pr": origin.pr["html_url"],
    }
    monkeypatch.setattr(
        auto_review.leader_host, "_snapshot", lambda *_: ({}, {}, [], adapter.client.tip)
    )
    monkeypatch.setattr(auto_review, "_test_candidate", suite)
    gate.sys.stdin.readline.side_effect = swap
    with pytest.raises(PolicyViolation, match="Integration packet"):
        auto_review.finish(adapter, LEADER_CREDENTIAL, args, KEY, record)
    suite.assert_called_once()
    assert suite.call_args.args[2] == packet
    assert (PACKET, None) not in adapter.client.downloads
    adapter.client._request.assert_not_called()


def test_wrong_integration_packet_stops_before_suite_or_prompt(review):
    adapter, origin = review
    packet = json.loads(origin.files[PROJECT_REPOSITORY, PACKET].content)
    packet["goal"] = "Different task"
    suite = Mock()
    with pytest.raises(PolicyViolation, match="Integration packet"):
        gate.merge_gate(
            adapter, LEADER_CREDENTIAL, KEY, True, expected_packet=packet, test_candidate=suite
        )
    suite.assert_not_called()
    gate.sys.stdin.readline.assert_not_called()
    adapter.client._request.assert_not_called()
