import json
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from jsonschema import Draft202012Validator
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

from madk_core import github_cli, merge_preview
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
    client.pr.update(
        merged=False, draft=False, changed_files=1, mergeable=True, merge_commit_sha="e" * 40
    )
    client.target = "b" * 40
    client.parents = ["b" * 40, CHECKPOINT_SHA]
    client.merged_tree = "f" * 40
    client.pr["base"].update(repo={"full_name": BUSINESS_REPOSITORY}, sha="b" * 40)
    client.pr_files = [{"filename": "src/api.py", "status": "modified"}]
    client.ci = "success"
    original = client.get_json

    def get(path, *, params=None):
        if "/git/ref/heads/" in path:
            return {
                "ref": "refs/heads/" + client.pr["base"]["ref"],
                "object": {"type": "commit", "sha": client.target},
            }
        if "/git/commits/" in path:
            sha = path.split("/")[-1]
            preview = sha == "e" * 40
            parents = ["b" * 40, CHECKPOINT_SHA] if preview else client.parents
            return {
                "sha": sha,
                "tree": {"sha": "f" * 40 if preview else client.merged_tree},
                "parents": [{"sha": value} for value in parents],
            }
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
        assert path == PULL + "/merge" and payload == {
            "sha": CHECKPOINT_SHA,
            "merge_method": "merge",
        }
        audit = client.get_contents(
            PROJECT_REPOSITORY, f".madk/merge-gates/{KEY}/{client.target}/confirmed.json"
        )
        assert json.loads(audit.content)["human_confirmed"] is True
        client.pr.update(state="closed", merged=True, merge_commit_sha="c" * 40)
        client.target = "c" * 40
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
    schema = Path(__file__).resolve().parents[1] / "schemas" / "merge-gate.schema.json"
    validator = Draft202012Validator(json.loads(schema.read_text(encoding="utf-8")))
    validator.validate(json.loads(audit.content))
    confirmation = client.get_contents(PROJECT_REPOSITORY, result["audit"] + "/confirmed.json")
    validator.validate(json.loads(confirmation.content))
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
            client.pr["base"]["sha"] = client.target = "d" * 40
            client.pr["draft"] = True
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


def test_stale_clean_preview_uses_actual_base_for_audit(ready, monkeypatch):
    client = ready.client
    client.target = "d" * 40
    client.parents = [client.target, CHECKPOINT_SHA]
    client.merged_tree = "9" * 40

    @contextmanager
    def rebuild(repo, base, head):
        assert (repo, base, head) == (BUSINESS_REPOSITORY, "d" * 40, CHECKPOINT_SHA)
        yield None, client.merged_tree

    monkeypatch.setattr(merge_preview, "candidate", rebuild)
    result = gate.merge_gate(ready, LEADER_CREDENTIAL, KEY, True)
    assert result["pr_base_sha"] == "b" * 40
    assert result["base_sha"] == "d" * 40
    assert result["merge_tree_sha"] == "9" * 40
    assert result["preview_source"] == "git"
    assert result["audit"].endswith("/" + "d" * 40)
    assert counts(ready) == (1, 1)


@pytest.mark.parametrize("case", ["base", "head", "tree", "target"])
def test_unexpected_merge_never_releases(ready, case):
    client = ready.client
    if case == "tree":
        client.merged_tree = "9" * 40
    elif case == "target":
        merge = client.put_json.side_effect

        def advance(*args):
            result = merge(*args)
            client.target = "d" * 40
            return result

        client.put_json.side_effect = advance
    else:
        client.parents[int(case == "head")] = "9" * 40
    with pytest.raises(PolicyViolation, match="Lease retained"):
        gate.merge_gate(ready, LEADER_CREDENTIAL, KEY, True)
    assert counts(ready) == (1, 0)
    client.put_json.assert_called_once()


def test_branch_advances_after_confirmation_without_pr_refresh(ready, monkeypatch):
    write = ready._write_immutable_json

    def advance(*args):
        write(*args)
        ready.client.target = "d" * 40

    monkeypatch.setattr(ready, "_write_immutable_json", advance)
    with pytest.raises(PolicyViolation, match="before merge"):
        gate.merge_gate(ready, LEADER_CREDENTIAL, KEY, True)
    ready.client.put_json.assert_not_called()
    assert counts(ready) == (1, 0)


def test_failed_combined_suite_stops_before_approval(ready):
    def fail(review, repo):
        assert review["merge_tree_sha"] == "f" * 40
        raise PolicyViolation("Integration suite failed")

    with pytest.raises(PolicyViolation, match="Integration suite"):
        gate.merge_gate(ready, LEADER_CREDENTIAL, KEY, True, test_candidate=fail)
    gate.sys.stdin.readline.assert_not_called()
    ready.client.put_json.assert_not_called()
    assert counts(ready) == (1, 0)
