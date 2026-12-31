"""Regression checks for the opt-in controller. Live evidence is recorded separately."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_github_adapter import assignment_packet
from test_goal_lifecycle import LEADER, PROJECT, REPO, goal_project, managed, server, validate  # noqa: F401
from test_outcome_context import install
from test_supervised import pilot  # noqa: F401
from test_worker import fixture  # noqa: F401

from madk_core import automation, leader_host, merge_gate, worker
from madk_core.device import GhClient
from madk_core.errors import NotFoundError, PolicyViolation
from madk_core.github_client import GitHubFile
from madk_core.github_snapshot import SnapshotClient
from madk_core.worker_host import supervised


def test_pinned_reads_never_cache_identity_or_default_branch(monkeypatch):
    client = SnapshotClient(PROJECT)
    calls = []
    sha = "a" * 40

    def get(path, **kw):
        calls.append(path)
        if "/git/trees/" in path:
            return {
                "truncated": False,
                "tree": [{"type": "blob", "mode": "100644", "path": "file", "sha": sha}],
            }
        return {"sha": sha}

    monkeypatch.setattr(client, "get_json", get)
    reads = []

    def read(self, repo, path, *, ref=None):
        reads.append(ref)
        return GitHubFile(content="text", sha=sha)

    monkeypatch.setattr(GhClient, "get_contents", read)
    for revision in (sha, sha, "c" * 40):
        assert client.get_contents(PROJECT, "file", ref=revision).content == "text"
        with pytest.raises(NotFoundError):
            client.get_contents(PROJECT, "missing", ref=revision)
        client.get_contents(PROJECT, "file")
        client.get_json("/user")
        client.project_revision(PROJECT)
    assert reads == [sha, None, None, None]
    assert calls.count("/user") == calls.count(f"/repos/{PROJECT}/commits/HEAD") == 3
    assert client.index.cache_info().misses == 2
    assert client.metrics["hits"] == 2


def test_truncated_tree_falls_back_and_mismatched_blob_fails_closed(monkeypatch):
    client = SnapshotClient(PROJECT)
    monkeypatch.setattr(client, "get_json", lambda *a, **kw: {"truncated": True})
    monkeypatch.setattr(GhClient, "get_contents", lambda *a, **kw: GitHubFile("x", "a"))
    assert client.get_contents(PROJECT, "file", ref="a" * 40).content == "x"
    client.index = lambda sha: {"file": {"sha": "b", "type": "blob", "mode": "100644"}}
    with pytest.raises(PolicyViolation):
        client.get_contents(PROJECT, "file", ref="b" * 40)


@pytest.mark.parametrize("change", ["pause", "mode", "registry", "smoke", "goal", "scope"])
def test_only_explicit_trusted_project(managed, change):  # noqa: F811
    adapter, args = managed
    cfg, agents = adapter.load_project_config(), adapter.load_agents_registry()
    cfg["policies"]["lifecycle"]["mode"] = "auto_delivery"
    for task in cfg["policies"]["outcome_control"]["tasks"].values():
        for criterion in task["criteria"]:
            criterion["proof"] = "product"
    validate("project", cfg)
    spec = {
        "project": PROJECT,
        "business": REPO,
        "contract": automation.contract(cfg, agents),
        "leader": args.device,
        "baseline": args.baseline,
    }
    automation.authorize(spec, cfg, agents)
    policy = cfg["policies"]
    rule = next(iter(policy["dispatch"]["outcomes"].values()))
    if change == "pause":
        policy["dispatch"]["paused"] = True
    elif change == "mode":
        policy["lifecycle"]["mode"] = "auto_dispatch"
    elif change == "registry":
        agents["agents"][0]["status"] = "disabled"
    elif change == "smoke":
        cfg["repositories"][0]["smoke_command"].append("different")
    elif change == "goal":
        rule["goal"] += " changed"
    else:
        rule["scope"].append("other")
    with pytest.raises(PolicyViolation):
        automation.authorize(spec, cfg, agents)


def test_restart_uses_original_publication(managed):  # noqa: F811
    adapter, args = managed
    config = adapter.load_project_config()
    config["policies"]["lifecycle"]["mode"] = "auto_delivery"
    install(adapter.client, config)
    item = leader_host.cycle(adapter, LEADER, args)
    before = adapter.client.put_count
    assert automation._recover(adapter, config, adapter.read_events()) == (
        item["worker"],
        item["assignment_id"],
    )
    assert before == adapter.client.put_count


@pytest.mark.parametrize("fixture", [goal_project()], indirect=True)
def test_delivery_replay_after_lost_local_process(pilot, server, fixture, monkeypatch):  # noqa: F811
    from madk_core.auto_worker import replay

    api, approvals, run = pilot
    server.reply = json.dumps(
        {"files": [{"path": "tests/test_api.py", "content": "def test_ok(): assert True\n"}]}
    )
    assert run("run", "--claim")[0] == 0
    original = supervised.stage
    authorized = []

    def automatic(adapter, credential, args):
        return original(adapter, credential, args, automatic=authorized.append)

    monkeypatch.setattr(supervised, "stage", automatic)
    code, rows, err = run("execute", "--codex-goal", "--confirm")
    assert code == 0, err
    folder = Path(rows[-1]["checklist_path"]).parent
    packet = supervised._read(folder / "packet.json")
    assert packet["assignment_id"] == assignment_packet()["assignment_id"]
    # The temporary automatic verification copy must not inherit host filters.
    (folder / "pytest.ini").write_text("[pytest]\naddopts = -k unrelated\n")
    original_deliver = worker._deliver

    def disconnect(args, folder):
        if args.publish is not None:
            raise OSError("lost process")
        return original_deliver(args, folder)

    monkeypatch.setattr(worker, "_deliver", disconnect)
    assert run("deliver", "--confirm")[0] != 0
    assert not approvals and not api.pulls and authorized
    tested = supervised._read(folder / "tested.json")
    before = list(server.calls)
    monkeypatch.setattr(worker, "_deliver", original_deliver)
    args = SimpleNamespace(device="worker-a")
    with supervised._no_hooks():
        replay(fixture, args, packet, folder, tested["session"], authorized.append)
    assert len(api.pulls) == 1 and before == server.calls and not approvals


def test_no_merge_on_head_change(monkeypatch):
    adapter = SimpleNamespace(agents_path=None, project_branch=None, config_path=None)
    monkeypatch.setattr(
        merge_gate,
        "_review",
        lambda *a: ({"recommendation": "merge", "checkpoint": "a" * 40}, "", "", {}),
    )
    monkeypatch.setattr(merge_gate, "_confirm", lambda *_: pytest.fail("unexpected challenge"))
    with pytest.raises(PolicyViolation, match="SHA"):
        merge_gate.merge_gate(adapter, "credential", "assignment", confirm=True, expected="b" * 40)


def test_auto_goal_explicitly_separates_ci_and_resumes_same_objective(tmp_path, monkeypatch):
    from madk_core.codex_session import goals

    packet = assignment_packet()
    packet["read_first"] = []
    cfg = goal_project()
    cfg["policies"]["lifecycle"]["mode"] = "auto_delivery"
    calls = []

    def capture(folder, work, objective, binding, timeout, verify, **options):
        calls.append((objective, options["resume"]))
        if not options["resume"]:
            goals._save(
                folder / "goal.json",
                {"binding": goals.digest([binding, str(work.resolve()), objective])},
            )
        return {"files": [{"path": packet["scope"][0], "content": "result"}]}

    monkeypatch.setattr(goals, "run_goal", capture)
    for resume in (False, True):
        goals.worker_goal(tmp_path, tmp_path, packet, cfg, 10, lambda: None, resume=resume)
    assert "post-publish evidence pending" in calls[0][0]
    assert calls[1] == (calls[0][0], True)


def test_failed_or_changed_acceptance_does_not_approve(tmp_path, monkeypatch):
    import hashlib

    from madk_core import auto_review

    (tmp_path / "repo").mkdir()
    monkeypatch.setattr(
        auto_review, "_git", lambda root, cmd, *a: "a" * 40 if cmd == "rev-parse" else ""
    )
    program = tmp_path / "accept.py"
    program.write_text("print('42')")
    args = SimpleNamespace(
        manifest=tmp_path / "auto.json",
        timeout=10,
        spec={"review_sha256": hashlib.sha256(program.read_bytes()).hexdigest()},
    )
    gate = {"checkpoint": "a" * 40}
    with pytest.raises(PolicyViolation, match="changed"):
        program.write_text("raise SystemExit")
        auto_review.evaluate(args, tmp_path, gate, {})
    args.spec["review_sha256"] = hashlib.sha256(program.read_bytes()).hexdigest()
    with pytest.raises(ValueError):
        auto_review.evaluate(args, tmp_path, gate, {})
