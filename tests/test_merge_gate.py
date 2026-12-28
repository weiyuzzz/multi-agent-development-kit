import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_delivery import (
    BUSINESS_REPOSITORY,
    CHECKPOINT_SHA,
    KEY,
    LEADER_CREDENTIAL,
    PROJECT_REPOSITORY,
    SID,
    WORKER_CREDENTIAL,
    counts,
    project,  # noqa: F401
    publish,
)

from madk_core import github_cli
from madk_core import merge_gate as gate
from madk_core.cli import main
from madk_core.errors import PolicyViolation

REPLY = f"MERGE {CHECKPOINT_SHA} STOPPED {SID}\n"
PULL = f"/repos/{BUSINESS_REPOSITORY}/pulls/7"


@pytest.fixture
def ready(request, monkeypatch):
    delivery = request.getfixturevalue("project")
    publish(delivery)
    adapter, _ = delivery
    client = adapter.client
    client.pr.update(merged=False, draft=False, changed_files=1)
    client.pr["base"].update(repo={"full_name": BUSINESS_REPOSITORY}, sha="b" * 40)
    client.pr_files = [{"filename": "src/api.py", "status": "modified"}]
    client.ci = "success"
    original = client.get_json

    def get(path, *, params=None):
        if path == PULL:
            return client.pr
        if path == PULL + "/files":
            return client.pr_files
        if path.endswith("/check-runs"):
            return {"total_count": 0, "check_runs": []}
        if path.endswith("/status"):
            return {"total_count": 1, "sha": CHECKPOINT_SHA, "state": client.ci}
        return original(path, params=params)

    def merge(path, payload):
        assert counts(adapter) == (1, 0)
        assert path == PULL + "/merge" and payload == {"sha": CHECKPOINT_SHA}
        audit = client.get_contents(
            PROJECT_REPOSITORY, f".madk/merge-gates/{KEY}/{'b' * 40}/confirmed.json"
        )
        assert json.loads(audit.content)["human_confirmed"] is True
        client.pr.update(state="closed", merged=True, merge_commit_sha="c" * 40)
        return {"merged": True, "sha": "c" * 40}

    monkeypatch.setattr(client, "get_json", get)
    client.put_json = Mock(side_effect=merge)
    terminal = Mock()
    terminal.isatty.return_value = True
    terminal.readline.return_value = REPLY
    monkeypatch.setattr(gate, "sys", SimpleNamespace(stdin=terminal, stderr=terminal))
    return adapter


def test_cli_preview_then_confirm(ready, monkeypatch, capsys):
    client = ready.client
    monkeypatch.setattr(github_cli, "GitHubClient", lambda *a, **kw: client)
    monkeypatch.setenv("GITHUB_TOKEN", "test")
    monkeypatch.setenv("MADK_AGENT_CREDENTIAL", LEADER_CREDENTIAL)
    args = [
        "github",
        "merge-gate",
        "--project-repository",
        PROJECT_REPOSITORY,
        "--assignment-id",
        KEY,
    ]
    writes = client.put_count
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["recommendation"] == "merge"
    assert client.put_count == writes
    client.put_json.assert_not_called()
    gate.sys.stdin.readline.assert_not_called()
    assert main(args + ["--confirm"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["lease_released"] and counts(ready) == (1, 1)
    audit = client.get_contents(PROJECT_REPOSITORY, result["audit"] + "/merged.json")
    assert json.loads(audit.content)["merge_commit"] == "c" * 40
    assert main(args + ["--confirm"]) == 2
    client.put_json.assert_called_once()


@pytest.mark.parametrize(
    "case",
    ["worker", "eof", "yes", "pipe", "draft", "rename", "partial", "failure", "pending", "drift"],
)
def test_no_writes(ready, case):
    client = ready.client
    writes = client.put_count
    credential = LEADER_CREDENTIAL
    if case == "worker":
        credential = WORKER_CREDENTIAL
    elif case in ("eof", "yes"):
        gate.sys.stdin.readline.return_value = "" if case == "eof" else "yes\n"
    elif case == "pipe":
        gate.sys.stdin.isatty.return_value = False
    elif case == "draft":
        client.pr["draft"] = True
    elif case == "rename":
        client.pr_files[0].update(status="renamed", previous_filename="outside")
    elif case == "partial":
        client.pr["changed_files"] = 101
    elif case == "drift":

        def change():
            client.pr["base"]["sha"] = "d" * 40
            return REPLY

        gate.sys.stdin.readline.side_effect = change
    else:
        client.ci = case
    with pytest.raises(PolicyViolation):
        gate.merge_gate(ready, credential, KEY, True)
    client.put_json.assert_not_called()
    assert client.put_count == writes and counts(ready) == (1, 0)


@pytest.mark.parametrize("merged", [False, True])
def test_no_release_without_verified_merge(ready, merged):
    ready.client.put_json.side_effect = None
    ready.client.put_json.return_value = {"merged": merged, "sha": "c" * 40}
    with pytest.raises(PolicyViolation, match="Merge"):
        gate.merge_gate(ready, LEADER_CREDENTIAL, KEY, True)
    ready.client.put_json.assert_called_once()
    assert counts(ready) == (1, 0)


@pytest.mark.parametrize("failure", ["confirmed", "merged"])
def test_audit_failure_stops_before_next_write(ready, monkeypatch, failure):
    write = ready._write_immutable_json

    def fail(path, data, message):
        if path.endswith(f"/{failure}.json"):
            raise OSError("audit unavailable")
        write(path, data, message)

    monkeypatch.setattr(ready, "_write_immutable_json", fail)
    with pytest.raises(OSError, match="audit unavailable"):
        gate.merge_gate(ready, LEADER_CREDENTIAL, KEY, True)
    assert ready.client.put_json.call_count == int(failure == "merged")
    assert counts(ready) == (1, 0)


def test_incomplete_acceptance_blocks_before_merge(request):
    delivery = request.getfixturevalue("project")
    adapter, report = delivery
    report["acceptance_checklist"][0]["passes"] = False
    publish(delivery)
    adapter.client.put_json = Mock()
    with pytest.raises(PolicyViolation, match="Confirm passes"):
        gate._review(adapter, LEADER_CREDENTIAL, KEY)
    adapter.client.put_json.assert_not_called()
    assert counts(adapter) == (1, 0)
