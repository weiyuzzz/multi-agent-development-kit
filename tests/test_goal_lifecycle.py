"""Offline supervised lifecycle. No credentials, models or devices are contacted."""

import json
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from jsonschema import Draft202012Validator
from test_delivery import Client
from test_github_adapter import BUSINESS_REPOSITORY as REPO
from test_github_adapter import CHECKPOINT_SHA as SHA
from test_github_adapter import LEADER_CREDENTIAL as LEADER
from test_github_adapter import PROJECT_REPOSITORY as PROJECT
from test_github_adapter import WORKER_B_CREDENTIAL, handoff_report
from test_github_adapter import WORKER_CREDENTIAL as WORKER
from test_leader_outcomes import A, B, setup
from test_outcome_context import install
from test_supervised import pilot  # noqa: F401
from test_worker import fixture  # noqa: F401

from madk_core import leader_host as host
from madk_core.cli import main
from madk_core.codex_session import goals
from madk_core.delivery import pr_text
from madk_core.errors import NotFoundError, PolicyViolation
from madk_core.github_adapter import GitHubProjectAdapter
from madk_core.models import acceptance_checklist
from madk_core.worker_host.claim import _candidate


class Remote(Client):
    def __init__(self):
        super().__init__()
        self.refs = {"main": "b" * 40}
        self.ci = "success"
        self.second_issue = Client()

    def get_json(self, path, *, params=None):
        if path == f"/repos/{PROJECT}/commits/HEAD":
            return {"sha": f"{self.put_count:040x}"}
        if path.startswith(f"/repos/{REPO}/git/ref/heads/"):
            branch = path.split("/heads/")[1]
            if branch not in self.refs:
                raise NotFoundError(branch)
            return {
                "ref": "refs/heads/" + branch,
                "object": {"type": "commit", "sha": self.refs[branch]},
            }
        if path.endswith("/check-runs"):
            return {"total_count": 0, "check_runs": []}
        if path.endswith("/status"):
            return {"total_count": 1, "sha": SHA, "state": self.ci}
        if "/issues/99" in path:
            response = self.second_issue.get_json(path.replace("/issues/99", "/issues/12"), params=params)
            return dict(response, number=99) if path.endswith("/99") else response
        return super().get_json(path, params=params)

    def post_json(self, path, payload):
        if path.endswith("/git/refs"):
            name = payload["ref"].split("/heads/")[1]
            assert name not in self.refs
            self.refs[name] = payload["sha"]
            return {}
        if "/issues/99" in path:
            return self.second_issue.post_json(path.replace("/issues/99", "/issues/12"), payload)
        return super().post_json(path, payload)


def validate(name, obj):
    file = Path(__file__).parents[1] / "schemas" / (name + ".schema.json")
    Draft202012Validator(json.loads(file.read_text())).validate(obj)


@pytest.fixture
def managed(tmp_path, monkeypatch):
    cfg, control = setup()
    cfg["repositories"][0]["smoke_command"] = ["python", "init"]
    control["tasks"][B]["depends"] = [A]
    cfg["policies"]["lifecycle"] = {
        "mode": "auto_dispatch",
        "baseline": "b1",
        "feedback": {},
        "tasks": {i: {"tests": ["python -m pytest -q"], "read_first": []} for i in (A, B)},
    }
    validate("project", cfg)
    (tmp_path / "STATE.md").write_text("milestone: v1\nKeep this\n")
    (tmp_path / "ROADMAP.md").write_text("### Phase 1: Demo\nRequirements: AC-0, AC-1\n")
    (tmp_path / "REQUIREMENTS.md").write_text(
        "".join(
            f"- [ ] **{c['id']}**: {c['title']}\n"
            for row in control["tasks"].values()
            for c in row["criteria"]
        )
    )
    client = Remote()
    install(client, cfg)
    adapter = GitHubProjectAdapter(client, PROJECT)
    args = SimpleNamespace(
        planning=tmp_path,
        state_dir=tmp_path / "host",
        device="leader-a",
        baseline="b1",
        apply=True,
        codex_goal=False,
        timeout=60,
        heartbeat_dir=tmp_path,
        quota_snapshot=tmp_path,
        approve_assignment=None,
        project_repository=PROJECT,
    )

    def quota(rows, agents, directory):
        for row in rows:
            row["quota"] = {"state": "known", "remaining_percent": 85}

    monkeypatch.setattr(host, "_attach_quota_snapshot", quota)
    monkeypatch.setattr(
        host, "observation", lambda *a: {"availability": "online", "freshness": "fresh"}
    )
    return adapter, args


def submit(adapter, packet, sid, credential=WORKER):
    key = packet["assignment_id"]
    adapter.register_session(sid, actor_credential=credential)
    report = handoff_report()
    for field in ("handoff_id", "quota_observation_id", "created_at", "checkpoint_pushed"):
        del report[field]
    report.update(
        issue_ref=packet["issue_ref"],
        changed_files=packet["scope"],
        assignment_id=key,
        branch=packet["branch"],
        from_session_id=sid,
        remaining=[],
        blockers=[],
        acceptance_checklist=acceptance_checklist(
            packet, [f"ac-{n + 1}" for n in range(len(packet["acceptance_criteria"]))]
        ),
    )
    title, body = pr_text(report)
    client = adapter.client
    client.branch_name = packet["branch"]
    url = f"https://github.com/{REPO}/pull/{len(client.refs)}"
    client.pr = {
        "title": title,
        "body": body,
        "state": "open",
        "html_url": url,
        "base": {"ref": "main"},
        "head": {"sha": SHA, "ref": packet["branch"], "repo": {"full_name": REPO}},
    }
    adapter.publish_delivery(report, url, "main", actor_credential=credential)


def release(adapter, key, sid):
    adapter.release_delivery(key, actor_credential=LEADER, stopped_session=sid, checkpoint=SHA)


def test_reject_rework_accept_unlock(managed):
    adapter, args = managed
    config = adapter.load_project_config()
    tasks = config["policies"]["outcome_control"]["tasks"]
    tasks[A]["workers"] = ["worker-a"]
    tasks[B]["workers"] = ["worker-b"]
    tasks[B]["criteria"][0]["proof"] = "product"
    install(adapter.client, config)
    identity = adapter.check_identity(WORKER, "worker-a")
    prior = None
    for index, result in enumerate(("rejected", "accepted")):
        receipt = host.cycle(adapter, LEADER, args)
        key = receipt["assignment_id"]
        assert receipt["published"] and receipt["issue"] == A
        assert not host.cycle(adapter, LEADER, args)["published"]
        status, packet, _ = _candidate(adapter, identity)
        assert status == "would_claim"
        validate("assignment-packet", packet)
        if index:
            assert packet["rework_of"] == prior and key != prior
        sid = f"session-{index}"
        submit(adapter, packet, sid)
        assert host.cycle(adapter, LEADER, args)["status"] == "awaiting_review"
        args.assignment_id, args.checkpoint, args.spent = key, SHA, 3
        args.feedback = "" if index else "Fix the missing validation"
        args.decision = [["AC-0", result, "ci", f"review-{index}"]]
        with pytest.raises(PolicyViolation, match="release"):
            host.decide(adapter, LEADER, args)
        release(adapter, key, sid)
        if index:
            with pytest.raises(PolicyViolation, match="merge"):
                host.decide(adapter, LEADER, args)
            adapter.client.pr.update(state="closed", merged_at="now", merged=True)
            adapter.client.ci = "failure"
            with pytest.raises(PolicyViolation, match="CI"):
                host.decide(adapter, LEADER, args)
            adapter.client.ci = "success"
        note = host.decide(adapter, LEADER, args)
        assert note["status"] == ("accepted" if index else "rework")
        writes = adapter.client.put_count
        assert host.decide(adapter, LEADER, args) == note
        assert adapter.client.put_count == writes
        validate("project", adapter.load_project_config())
        prior = key
    assert "[x] **AC-0**" in (args.planning / "REQUIREMENTS.md").read_text()
    assert "Keep this" in (args.planning / "STATE.md").read_text(encoding="utf8")
    downstream = host.cycle(adapter, LEADER, args)
    assert downstream["issue"] == B and downstream["worker"] == "worker-b"
    identity_b = adapter.check_identity(WORKER_B_CREDENTIAL, "worker-b")
    status, packet, _ = _candidate(adapter, identity_b)
    assert status == "would_claim" and packet["dependencies"] == [A]
    submit(adapter, packet, "session-b", WORKER_B_CREDENTIAL)
    assert host.cycle(adapter, LEADER, args)["status"] == "awaiting_review"
    args.assignment_id = packet["assignment_id"]
    args.decision = [["AC-1", "accepted", "ci", "review-b"]]
    release(adapter, args.assignment_id, "session-b")
    adapter.client.pr.update(state="closed", merged_at="now", merged=True)
    assert host.decide(adapter, LEADER, args)["status"] == "accepted"
    assert (args.planning / "REQUIREMENTS.md").read_text().count("[x]") == 2
    assert host.cycle(adapter, LEADER, args)["status"] == "idle"


def test_repair_after_lost_comment(managed):
    from madk_core.github_client import GitHubApiError

    adapter, args = managed
    adapter.client.fail_next_comment = True
    with pytest.raises(GitHubApiError):
        host.cycle(adapter, LEADER, args)
    (first,) = adapter.read_events()
    receipt = host.cycle(adapter, LEADER, args)
    assert receipt["assignment_id"] == first["aggregate_id"]
    assert receipt["published"] and len(adapter.read_events()) == 1
    assert len(adapter.client.comments) == 1


def test_cli_read_only_then_confirm(managed, monkeypatch, capsys):
    adapter, args = managed
    monkeypatch.setattr(
        "madk_core.worker_host.flow.SnapshotClient", lambda project: adapter.client
    )
    monkeypatch.setattr(host.worker, "device_secret", lambda *a: LEADER)
    cfg = adapter.load_project_config()
    cfg["policies"]["lifecycle"]["mode"] = "supervised"
    install(adapter.client, cfg)
    argv = [
        "leader",
        "cycle",
        "--device",
        args.device,
        "--project-repository",
        PROJECT,
        "--state-dir",
        str(args.state_dir),
        "--planning",
        str(args.planning),
        "--baseline",
        args.baseline,
        "--heartbeat-dir",
        ".",
        "--quota-snapshot",
        ".",
    ]
    assert main(argv) == 0
    preview = json.loads(capsys.readouterr().out)
    assert not preview["published"] and not adapter.client.put_count
    assert main(argv + ["--apply"]) == 2
    assert len(adapter.client.refs) == 1
    assert main(argv + ["--apply", "--approve-assignment", preview["approval"]]) == 0
    assert len(adapter.read_events()) == 1


def test_paused_stale_or_changed_plan(managed, monkeypatch):
    adapter, args = managed
    config = adapter.load_project_config()
    config["policies"]["dispatch"]["paused"] = True
    install(adapter.client, config)
    assert not host.cycle(adapter, LEADER, args)["published"]
    config["policies"]["dispatch"]["paused"] = False
    install(adapter.client, config)
    monkeypatch.setattr(host, "observation", lambda *args: None)
    assert not host.cycle(adapter, LEADER, args)["published"]
    (args.planning / "REQUIREMENTS.md").write_text("- [ ] AC-0: Changed\n")
    with pytest.raises(PolicyViolation, match="GSD"):
        host.cycle(adapter, LEADER, args)
    assert not adapter.read_events()


class Server:
    def __init__(self):
        self.calls = []
        self.status = "active"

    def call(self, method, params):
        self.calls.append(method)
        if method in ("thread/start", "thread/resume"):
            self.cwd = params["cwd"]
            return {"thread": {"id": "t", "cwd": self.cwd}}
        if method == "thread/goal/get" and not hasattr(self, "objective"):
            return {"goal": None}
        if method == "thread/goal/set":
            self.objective = params["objective"]
        if method in ("thread/goal/get", "thread/goal/set"):
            return {
                "goal": {
                    "objective": self.objective,
                    "status": self.status,
                    "threadId": "t",
                    "tokensUsed": 37,
                }
            }
        if method == "thread/read":
            turns = []
            if self.status == "complete":
                turns = [
                    {
                        "id": str(i),
                        "status": "completed",
                        "items": [
                            {
                                "type": "agentMessage",
                                "text": getattr(self, "reply", '{"proceed":true}'),
                            }
                        ],
                    }
                    for i in range(2)
                ]
            return {
                "thread": {"id": "t", "cwd": self.cwd, "status": {"type": "idle"}, "turns": turns}
            }
        assert method == "turn/start"
        self.status = "complete"
        return {}


@pytest.fixture
def server(monkeypatch):
    stub = Server()

    @contextmanager
    def connect(*a, **kw):
        yield stub

    monkeypatch.setattr(goals, "connect", connect)
    monkeypatch.setattr(goals.time, "sleep", lambda _: None)
    return stub


def test_goal_reconnect_and_binding(tmp_path, server):
    def run(**kw):
        return goals.run_goal(tmp_path, tmp_path, "one", "test", 20, lambda: None, **kw)

    assert run()["proceed"]
    assert run(resume=True)["proceed"]
    assert server.calls.count("turn/start") == server.calls.count("thread/goal/set") == 1
    receipt = json.loads((tmp_path / "goal-result.json").read_text())
    validate("goal-receipt", receipt)
    validate("goal-receipt", json.loads((tmp_path / "goal.json").read_text()))
    assert receipt["turns"] == ["0", "1"] and receipt["tokens"] == 37
    server.objective = "edited"
    with pytest.raises(PolicyViolation, match="changed"):
        run(resume=True)


@pytest.mark.parametrize("case", ["resume", "used", "partial", "output", "changed", "held", "error"])
def test_worker_empty_interrupt_recovery(tmp_path, server, case):
    objective = "bounded recovery"
    identity = goals.digest(["key", str(tmp_path.resolve()), objective])
    goals._save(tmp_path / "goal.json", {"version": 1, "binding": identity, "thread": "t"})
    server.cwd, server.objective = str(tmp_path), objective
    server.status = "paused" if case == "held" else "active"
    previous = {
        "id": "original", "status": "interrupted", "itemsView": "partial" if case == "partial" else "full",
        "items": [{"type": "agentMessage"}] if case == "output" else [],
        "error": {} if case == "error" else None,
    }
    original = server.call

    def observe(method, params):
        if method == "thread/resume":
            server.status = "complete"
        result = original(method, params)
        if method == "thread/goal/get" and server.status == "active":
            result["goal"]["tokensUsed"] = 1 if case == "used" else 0
        if method == "thread/read":
            thread = result["thread"]
            if "thread/resume" not in server.calls:
                thread["status"]["type"] = "notLoaded"
            elif case == "changed":
                previous["id"] = "replaced"
            thread["turns"].insert(0, dict(previous))
        return result

    server.call = observe

    def resume():
        return goals.run_goal(
            tmp_path, tmp_path, objective, "key", 20, lambda: None,
            resume=True, worker_recovery=True,
        )

    receipt = tmp_path / "goal-result.json"
    if case == "resume":
        assert resume()["proceed"]
        result = json.loads(receipt.read_text())
        validate("goal-receipt", result)
        assert result["empty_interrupted"] == ["original"]
        assert result["turns"] == ["original", "0", "1"]
    else:
        with pytest.raises(PolicyViolation):
            resume()
        assert not receipt.exists()
        if case != "changed":
            assert "thread/resume" not in server.calls
    assert not set(server.calls) & {"thread/goal/set", "turn/start"}


@pytest.mark.parametrize("status", ["blocked", "paused", "budgetLimited", "usageLimited"])
def test_goal_hold_stops_dispatch(managed, server, status):
    adapter, args = managed
    server.status = status
    args.codex_goal = True
    with pytest.raises(PolicyViolation, match="held"):
        host.cycle(adapter, LEADER, args)
    assert not adapter.read_events()


def goal_project():
    cfg, _ = setup()
    cfg["policies"]["lifecycle"] = {
        "mode": "supervised",
        "baseline": "b1",
        "feedback": {},
        "tasks": {A: {"tests": ["python -m pytest -q"], "read_first": []}},
    }
    return cfg


@pytest.mark.parametrize("fixture", [goal_project()], indirect=True)
def test_worker_goal_delivers_only_after_approval(pilot, server):  # noqa: F811
    api, approvals, run = pilot
    server.reply = json.dumps(
        {"files": [{"path": "tests/test_api.py", "content": "def test_ok(): assert True\n"}]}
    )
    assert run("run", "--claim")[0] == 0
    assert run("execute", "--codex-goal")[0] == 0
    assert not server.calls
    code, rows, err = run("execute", "--codex-goal", "--confirm")
    assert code == 0, err
    assert "AC-0" in server.objective
    checklist = Path(rows[-1]["checklist_path"])
    assert not api.pulls and approvals == ["execute"]
    data = json.loads(checklist.read_text())
    assert not data[0]["passes"]
    data[0]["passes"] = True
    checklist.write_text(json.dumps(data))
    folder = checklist.parent
    schema = Path(__file__).parents[1] / "docs/worker-execution.schema.json"
    Draft202012Validator(json.loads(schema.read_text())).validate(
        json.loads((folder / "execution.json").read_text())
    )
    receipt = folder / "goal-result.json"
    before = receipt.read_text()
    receipt.write_text(json.dumps(dict(json.loads(before), tokens=1)))
    assert run("deliver")[0] != 0
    receipt.write_text(before)
    code, rows, err = run("deliver", "--confirm")
    assert code == 0, err
    assert rows[0]["turn_tokens"] == 37 and approvals == ["execute", "deliver"]
    assert rows[-1]["delivery"]["delivery_persisted"] and not rows[-1]["lease_released"]


def test_pause_before_branch(managed, server, monkeypatch):
    adapter, args = managed
    args.codex_goal = True
    original = server.call

    def pause(method, params):
        response = original(method, params)
        if method == "turn/start":
            config = adapter.load_project_config()
            config["policies"]["dispatch"]["paused"] = True
            install(adapter.client, config)
        return response

    monkeypatch.setattr(server, "call", pause)
    with pytest.raises(PolicyViolation, match="replan"):
        host.cycle(adapter, LEADER, args)
    assert len(adapter.client.refs) == 1 and not adapter.read_events()


def test_replay_concurrent_review(managed, monkeypatch):
    adapter, args = managed
    key = host.cycle(adapter, LEADER, args)["assignment_id"]
    packet = adapter.get_assignment_packet(A, key)
    submit(adapter, packet, "sid")
    release(adapter, key, "sid")
    args.assignment_id, args.checkpoint, args.spent = key, SHA, 1
    args.feedback = "Fix the missing validation"
    args.decision = [["AC-0", "rejected", "ci", "check1"]]
    put = adapter.client.put_contents

    def lost(*a, **kw):
        put(*a, **kw)
        raise OSError("lost reply")

    monkeypatch.setattr(adapter.client, "put_contents", lost)
    with pytest.raises(OSError, match="lost reply"):
        host.decide(adapter, LEADER, args)
    assert host.decide(adapter, LEADER, args)["status"] == "rework"
    args.feedback = "different"
    with pytest.raises(PolicyViolation, match="conflicting"):
        host.decide(adapter, LEADER, args)


def test_prepare_from_gsd_is_paused_and_not_credited(tmp_path):
    root = Path(__file__).parents[1]
    bindings = root / "examples/leader/lifecycle.json"
    validate("lifecycle-plan", json.loads(bindings.read_text()))
    out = tmp_path / "proposal.json"
    argv = [
        "leader",
        "prepare",
        "--project",
        str(root / "examples/leader/project.json"),
        "--bindings",
        str(bindings),
        "--planning",
        str(root / "examples/leader/planning"),
        "--output",
        str(out),
    ]
    assert main(argv) == 0
    cfg = json.loads(out.read_text())
    validate("project", cfg)
    assert cfg["policies"]["lifecycle"]["mode"] == "manual"
    assert cfg["policies"]["dispatch"]["paused"]
    assert cfg["policies"]["outcome_control"]["allow_reserved_during_review"] is False
    assert host.project_state(cfg["policies"])["accepted"] == 0
    assert main(argv) == 2


def test_goal_consents_once_and_never_overrides_quota(managed, server, monkeypatch):
    adapter, args = managed
    args.codex_goal = True
    args.apply = False
    assert host.cycle(adapter, LEADER, args)["status"] == "dispatch"
    assert not server.calls
    args.apply = True
    assert host.cycle(adapter, LEADER, args)["published"]
    assert not host.cycle(adapter, LEADER, args)["published"]
    assert server.calls.count("thread/goal/set") == 1
    assert server.calls.count("turn/start") == 1


def test_held_repair_cannot_overwrite_branch(managed):
    adapter, args = managed
    args.apply = False
    name = host.cycle(adapter, LEADER, args)["packet"]["branch"]
    adapter.client.refs[name] = "d" * 40
    args.apply = True
    with pytest.raises(PolicyViolation, match="branch drift"):
        host.cycle(adapter, LEADER, args)
    assert adapter.client.refs[name] == "d" * 40 and not adapter.read_events()


def test_long_running_leader_lock(managed):
    from madk_core.worker_host.store import HostAlreadyRunning, StateStore

    adapter, args = managed
    args.action = "cycle"
    args.rounds, args.interval = 1, 60
    with (
        StateStore(args.state_dir).host_lock(PROJECT, args.device),
        pytest.raises(HostAlreadyRunning),
    ):
        host.run(adapter, LEADER, args)
    assert not adapter.read_events()


def test_gsd_does_not_erase_unrelated_content(managed):
    adapter, args = managed
    roadmap = args.planning / "ROADMAP.md"
    roadmap.write_bytes(
        b"\xef\xbb\xbf"
        + roadmap.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        + b"Operator note\r\n"
    )
    host.cycle(adapter, LEADER, args)
    first = roadmap.read_bytes()
    assert b"Operator note\r\n" in first and first.startswith(b"\xef\xbb\xbf")
    host.cycle(adapter, LEADER, args)
    assert roadmap.read_bytes() == first


def test_review_goal_cannot_approve_or_release(managed, server):
    adapter, args = managed
    key = host.cycle(adapter, LEADER, args)["assignment_id"]
    submit(adapter, adapter.get_assignment_packet(A, key), "sid")
    writes = adapter.client.put_count
    args.codex_goal = True
    server.reply = '{"inspect":["AC-0"]}'
    result = host.cycle(adapter, LEADER, args)
    assert "update_goal" in server.objective and "Never call tools" not in server.objective
    assert result["review"]["approval_required"]
    assert result["review"]["inspect"] == ["AC-0"]
    assert not result["review"]["lease_released"]
    assert adapter.client.put_count == writes
    assert not adapter.load_project_config()["policies"]["outcome_control"]["batches"]


def test_unchanged_approval_is_not_valid_after_worker_change(managed):
    adapter, args = managed
    cfg = adapter.load_project_config()
    cfg["policies"]["lifecycle"]["mode"] = "supervised"
    install(adapter.client, cfg)
    args.apply = False
    args.approve_assignment = host.cycle(adapter, LEADER, args)["approval"]
    cfg["policies"]["outcome_control"]["tasks"][A]["workers"] = ["worker-b"]
    install(adapter.client, cfg)
    args.apply = True
    with pytest.raises(PolicyViolation, match="confirm"):
        host.cycle(adapter, LEADER, args)
    assert not adapter.read_events()


def test_missing_quota_is_not_capacity(managed, monkeypatch):
    adapter, args = managed
    monkeypatch.setattr(host, "_attach_quota_snapshot", lambda *a: None)
    assert not host.cycle(adapter, LEADER, args)["published"]
    assert not adapter.read_events()


def test_goal_resume_after_lost_reply_does_not_repeat_turn(server, tmp_path, monkeypatch):
    original = server.call

    def lost(method, params):
        result = original(method, params)
        if method == "turn/start":
            raise RuntimeError("lost reply")
        return result

    monkeypatch.setattr(server, "call", lost)
    with pytest.raises(RuntimeError, match="lost reply"):
        goals.run_goal(tmp_path, tmp_path, "goal", "key", 15, lambda: None)
    assert goals.run_goal(tmp_path, tmp_path, "goal", "key", 15, lambda: None, resume=True)[
        "proceed"
    ]
    assert server.calls.count("turn/start") == 1


def test_rework_restores_only_exact_base(managed, monkeypatch):
    from madk_core.github_client import GitHubFile
    from madk_core.worker_host.supervised import _revision_files

    adapter, args = managed
    key = host.cycle(adapter, LEADER, args)["assignment_id"]
    packet = adapter.get_assignment_packet(A, key)
    submit(adapter, packet, "session-1")
    release(adapter, key, "session-1")
    args.assignment_id, args.checkpoint, args.spent = key, SHA, 2
    args.feedback = "add coverage"
    args.decision = [["AC-0", "rejected", "ci", "check-2"]]
    host.decide(adapter, LEADER, args)
    retry = host.cycle(adapter, LEADER, args)
    packet = adapter.get_assignment_packet(A, retry["assignment_id"])
    client = adapter.client
    client.files[REPO, "src/api.py"] = GitHubFile("def api(): pass\n", "blob")
    entry = {"filename": "src/api.py", "status": "modified"}
    monkeypatch.setattr(
        client,
        "get_json",
        lambda path: {"sha": SHA, "parents": [{"sha": "b" * 40}], "files": [entry]},
    )
    assert _revision_files(adapter, packet, REPO, "c" * 40) == (SHA, [])
    assert _revision_files(adapter, packet, REPO, "b" * 40) == (
        SHA,
        [{"path": "src/api.py", "content": "def api(): pass\n"}],
    )
    entry["filename"] = "out-of-scope"
    with pytest.raises(PolicyViolation, match="Reconcile"):
        _revision_files(adapter, packet, REPO, "b" * 40)


def test_review_requires_explicit_rejection_for_feedback(managed):
    from madk_core.lifecycle import packet_for, project_review

    adapter, _ = managed
    config = adapter.load_project_config()
    packet = packet_for(config, A, "worker-a")
    with pytest.raises(PolicyViolation, match="feedback"):
        project_review(
            config,
            packet,
            [
                {
                    "id": "AC-0",
                    "sha": SHA,
                    "evidence": "ci1",
                    "environment": "ci",
                    "result": "accepted",
                }
            ],
            1,
            "  ",
        )


def test_yaml_review_preserves_other_fields_and_comments(managed):
    import yaml

    from madk_core.lifecycle import packet_for, project_review

    adapter, _ = managed
    cfg = adapter.load_project_config()
    original = "# operator note\n" + yaml.safe_dump(cfg, sort_keys=False)
    first = packet_for(cfg, A, "worker-a")
    evidence = {"id": "AC-0", "sha": SHA, "evidence": "ci1", "environment": "ci"}
    rejected = project_review(cfg, first, [dict(evidence, result="rejected")], 2, "Needs tests")
    after = host._serialize_review("project.yml", original, cfg, rejected, A)
    assert after.startswith("# operator note\n") and yaml.safe_load(after) == rejected
    second = packet_for(rejected, A, "worker-a", first["assignment_id"])
    accepted = project_review(rejected, second, [dict(evidence, result="accepted")], 1, "")
    final = host._serialize_review("project.yml", after, rejected, accepted, A)
    assert final.startswith("# operator note\n") and yaml.safe_load(final) == accepted


def test_mixed_review_needs_verified_merge_before_credit(managed):
    adapter, args = managed
    cfg = adapter.load_project_config()
    policies = cfg["policies"]
    policies["dispatch"]["outcomes"][A]["acceptance_criteria"].append("Check edge cases")
    policies["outcome_control"]["tasks"][A]["criteria"].append(
        {"id": "AC-2", "title": "Check edge cases", "weight": 10, "proof": "product"}
    )
    install(adapter.client, cfg)
    with (args.planning / "REQUIREMENTS.md").open("a") as f:
        f.write("- [ ] AC-2: Check edge cases\n")
    with (args.planning / "ROADMAP.md").open("a") as f:
        f.write("Requirements: AC-2\n")
    key = host.cycle(adapter, LEADER, args)["assignment_id"]
    submit(adapter, adapter.get_assignment_packet(A, key), "session-mixed")
    release(adapter, key, "session-mixed")
    args.assignment_id, args.checkpoint, args.spent = key, SHA, 2
    args.feedback = "Cover boundary cases"
    args.decision = [
        ["AC-0", "accepted", "ci", "check-main"],
        ["AC-2", "rejected", "ci", "check-edge"],
    ]
    with pytest.raises(PolicyViolation, match="merge"):
        host.decide(adapter, LEADER, args)
    assert not adapter.load_project_config()["policies"]["outcome_control"]["batches"]
    assert "[x]" not in (args.planning / "REQUIREMENTS.md").read_text()


def test_handoff_release_frees_capacity_but_never_reassigns(managed):
    adapter, args = managed
    first = host.cycle(adapter, LEADER, args)
    key = first["assignment_id"]
    packet = adapter.get_assignment_packet(A, key)
    credential = WORKER if first["worker"] == "worker-a" else WORKER_B_CREDENTIAL
    report = dict(
        handoff_report(),
        assignment_id=key,
        branch=packet["branch"],
        acceptance_checklist=acceptance_checklist(packet),
    )
    adapter.client.branch_name = packet["branch"]
    sid = report["from_session_id"]
    adapter.register_session(sid, actor_credential=credential)
    adapter.publish_handoff(report, actor_credential=credential)
    before = adapter.read_events()
    assert host.cycle(adapter, LEADER, args)["status"] == "awaiting_stop_confirmation"
    assert adapter.read_events() == before
    adapter.release_handoff(
        report["handoff_id"], stopped_session=sid, checkpoint=SHA, actor_credential=LEADER
    )
    released = adapter.read_events()
    for _ in range(2):
        result = host.cycle(adapter, LEADER, args)
        assert result["status"] == "awaiting_transfer" and result["assignments"] == [key]
        assert not result["published"] and not result["execution_authorized"]
        assert adapter.read_events() == released
    config = adapter.load_project_config()
    config["policies"]["outcome_control"]["tasks"][B]["depends"] = []
    install(adapter.client, config)
    other = host.cycle(adapter, LEADER, args)
    assert other["published"] and other["issue"] == B
    assert other["assignment_id"] != key


def test_prepare_preserves_cross_repo_budget_and_policy():
    from madk_core.gsd_sync import prepare

    folder = Path(__file__).parents[1] / "examples/leader"
    project = json.loads((folder / "project.json").read_text())
    target = "demo/other"
    project["repositories"].append(dict(project["repositories"][0], full_name=target, role="other"))
    bindings = json.loads((folder / "lifecycle.json").read_text())
    issue = next(iter(bindings["tasks"]))
    task = bindings["tasks"][issue]
    task.update(delivery_repository=target, context_budget=12000)
    validate("lifecycle-plan", bindings)
    for allowed in (False, True):
        project["policies"]["outcome_control"]["allow_reserved_during_review"] = allowed
        result = prepare(project, folder / "planning", bindings)
        validate("project", result)
        assert result["policies"]["outcome_control"]["allow_reserved_during_review"] is allowed
        packet = host.packet_for(result, issue, "worker-a")
        assert packet["delivery_repository"] == target and packet["context_budget"] == 12000
        validate("assignment-packet", packet)
    task["context_budget"] = True
    with pytest.raises(PolicyViolation):
        prepare(project, folder / "planning", bindings)
    task.update(delivery_repository="demo/unknown", context_budget=10)
    with pytest.raises(PolicyViolation):
        prepare(project, folder / "planning", bindings)


def test_cross_repository_cycle_uses_only_delivery_target_for_code(managed, monkeypatch):
    adapter, args = managed
    config = adapter.load_project_config()
    code = "acme/code"
    client = adapter.client
    client.code_repository = code
    config["repositories"].append(dict(config["repositories"][0], full_name=code, role="other"))
    del config["repositories"][0]["smoke_command"]
    config["policies"]["outcome_control"]["tasks"][A]["delivery_repository"] = code
    config["policies"]["lifecycle"]["tasks"][A].update(read_first=["README.md"], context_budget=800)
    install(client, config)
    get, post = client.get_json, client.post_json
    seen = []

    def read(path, *, params=None):
        if path.startswith(f"/repos/{code}"):
            seen.append(path)
            if path == f"/repos/{code}":
                return {"full_name": code, "default_branch": "main"}
            if path.endswith("/commits/HEAD"):
                return {"sha": client.refs["main"]}
            if path.endswith("/contents/README.md"):
                assert params["ref"] == client.refs["main"]
                return {"type": "file", "path": "README.md"}
            if "/git/ref/heads/" in path:
                return get(path.replace(code, REPO), params=params)
        if path.startswith(f"/repos/{REPO}"):
            assert "/issues/" in path
        return get(path, params=params)

    def write(path, data):
        if path.endswith("/git/refs"):
            assert path == f"/repos/{code}/git/refs"
            assert f"/repos/{code}/contents/README.md" in seen
        return post(path, data)

    monkeypatch.setattr(client, "get_json", read)
    monkeypatch.setattr(client, "post_json", write)
    receipt = host.cycle(adapter, LEADER, args)
    packet = adapter.get_assignment_packet(A, receipt["assignment_id"])
    assert packet["delivery_repository"] == code and packet["context_budget"] == 800
    assert receipt["published"] and packet["branch"] in client.refs
    assert not host.cycle(adapter, LEADER, args)["published"]
    assert (
        host.packet_for(config, A, receipt["worker"], packet["assignment_id"])[
            "delivery_repository"
        ]
        == code
    )


def _reject_first_attempt(adapter, args):
    first = host.cycle(adapter, LEADER, args)
    key = first["assignment_id"]
    packet = adapter.get_assignment_packet(A, key)
    submit(
        adapter,
        packet,
        "original",
        WORKER if first["worker"] == "worker-a" else WORKER_B_CREDENTIAL,
    )
    release(adapter, key, "original")
    args.assignment_id, args.checkpoint, args.spent = key, SHA, 3
    args.feedback = "Correct the validation"
    args.decision = [["AC-0", "rejected", "ci", "review-1"]]
    assert host.decide(adapter, LEADER, args)["status"] == "rework"
    return key


@pytest.mark.parametrize(
    ("stage", "mode", "rework"),
    [
        ("branch", "auto_dispatch", False),
        ("event", "supervised", False),
        ("packet", "auto_delivery", False),
        ("retry", "auto_dispatch", True),
        ("comment", "auto_dispatch", True),
    ],
)
def test_dispatch_rechecks_local_evidence_before_write(managed, monkeypatch, stage, mode, rework):
    from madk_core.github_client import GitHubConflictError

    adapter, args = managed
    client = adapter.client
    cfg = adapter.load_project_config()
    cfg["policies"]["lifecycle"]["mode"] = mode
    install(client, cfg)
    prior = _reject_first_attempt(adapter, args) if rework else None
    args.apply = False
    preview = host.cycle(adapter, LEADER, args)
    key = preview["assignment_id"]
    packet = preview["packet"]
    assert packet.get("rework_of") == prior
    args.apply = True
    if mode == "supervised":
        args.approve_assignment = preview["approval"]
    path = f".madk/assignments/{key}.json"
    events, comments = len(adapter.read_events()), len(client.comments)
    requirements = args.planning / "REQUIREMENTS.md"
    original = requirements.read_bytes()

    def withdraw():
        if stage == "event":
            requirements.write_bytes(original.replace(b"[ ] **AC-0**", b"[x] **AC-0**"))
        elif stage == "packet":
            patch.setattr(host, "_attach_quota_snapshot", lambda *a: None)
        else:
            patch.setattr(host, "observation", lambda *a: None)

    def intercept(*a, **kw):
        # Lose eligibility during the final Issue or identity lookup.
        read = getattr(adapter, lookup)

        def change_after_read(*a, **kw):
            result = read(*a, **kw)
            withdraw()
            return result

        patch.setattr(adapter, lookup, change_after_read)
        return publish(*a, **kw)

    def read_packet(repo, name, **kw):
        try:
            return get(repo, name, **kw)
        finally:
            if name == path:
                withdraw()

    def conflict(repo, name, *a, **kw):
        if name == path:
            withdraw()
            raise GitHubConflictError("retry", status_code=409, path=name)
        return put(repo, name, *a, **kw)

    with monkeypatch.context() as patch:
        if stage == "packet":
            get = client.get_contents
            patch.setattr(client, "get_contents", read_packet)
        elif stage == "retry":
            put = client.put_contents
            patch.setattr(client, "put_contents", conflict)
        else:
            owner, method, lookup = {
                "branch": (host, "_branch", "get_issue"),
                "event": (adapter, "_append_event", "_authenticate_actor"),
                "comment": (adapter, "_ensure_issue_comment", "_authenticate_actor"),
            }[stage]
            publish = getattr(owner, method)
            patch.setattr(owner, method, intercept)
        with pytest.raises(PolicyViolation, match="GSD" if stage == "event" else "capacity"):
            host.cycle(adapter, LEADER, args)

    assert (packet["branch"] in client.refs) == (stage != "branch")
    assert len(adapter.read_events()) == events + (stage not in ("branch", "event"))
    assert ((PROJECT, path) in client.files) == (stage == "comment")
    assert len(client.comments) == comments
    if stage == "event":
        assert requirements.read_bytes() != original
        requirements.write_bytes(original)
    resumed = host.cycle(adapter, LEADER, args)
    assert resumed["published"] and resumed["assignment_id"] == key
    assert adapter.get_assignment_packet(A, key) == packet
    assert len(adapter.read_events()) == events + 1
    assert len(client.comments) == comments + 1


def test_rework_requires_current_baseline_release_review_and_same_target(managed):
    from copy import deepcopy

    adapter, args = managed
    key = _reject_first_attempt(adapter, args)
    cfg = adapter.load_project_config()
    reg = adapter.load_agents_registry()
    events = adapter.read_events()
    retry = host.packet_for(cfg, A, "worker-a", key)
    gate = host.decisions.gate
    assert not gate(cfg, retry, events, reg)["execution_authorized"]
    with pytest.raises(PolicyViolation, match="unverified rework"):
        gate(cfg, retry, [e for e in events if e["event_type"] != "lease.released"], reg)
    changed = deepcopy(cfg)
    changed["policies"]["lifecycle"]["feedback"].clear()
    with pytest.raises(PolicyViolation, match="unverified rework"):
        gate(changed, retry, events, reg)
    changed = deepcopy(cfg)
    changed["policies"]["outcome_control"]["tasks"][A]["delivery_repository"] = "acme/other"
    with pytest.raises(PolicyViolation, match="unverified rework"):
        gate(changed, host.packet_for(changed, A, "worker-a", key), events, reg)
    for field in ("outcome_control", "lifecycle"):
        changed = deepcopy(cfg)
        del changed["policies"][field]
        with pytest.raises(PolicyViolation, match="unmanaged rework"):
            gate(changed, retry, events, reg)
    assert adapter.read_events() == events
    second = host.cycle(adapter, LEADER, args)
    bound = adapter.get_assignment_packet(A, second["assignment_id"])
    assert bound["rework_of"] == key
    history = adapter.read_events()
    del bound["rework_of"]
    with pytest.raises(PolicyViolation, match="rework binding"):
        gate(cfg, bound, history, reg, starting=True)


def test_manual_mode_cannot_publish_even_with_approval(managed):
    adapter, args = managed
    cfg = adapter.load_project_config()
    cfg["policies"]["lifecycle"]["mode"] = "manual"
    install(adapter.client, cfg)
    result = host.cycle(adapter, LEADER, args)
    args.approve_assignment = result["approval"]
    assert not host.cycle(adapter, LEADER, args)["published"]
    assert not adapter.read_events() and list(adapter.client.refs) == ["main"]
