"""Offline acceptance for the supervised Leader workflow."""

import json
from copy import deepcopy
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from test_github_adapter import ISSUE_REF as A
from test_github_adapter import (
    LEADER_CREDENTIAL,
    PROJECT_REPOSITORY,
    FakeGitHubClient,
    agent_registry,
    assignment_packet,
)
from test_outcome_context import install, project

from madk_core.cli import main
from madk_core.config import validate_project_config
from madk_core.control import project_state
from madk_core.decisions import gate, recommend
from madk_core.errors import PolicyViolation
from madk_core.github_adapter import GitHubProjectAdapter
from madk_core.quota_scheduling import suggest_schedule
from madk_core.worker_host.claim import _candidate

B = A.split("#")[0] + "#99"
SHA = "a" * 40


def setup():
    cfg = project(budget=8)
    cfg["policies"]["dispatch"]["outcomes"][B] = dict(
        deepcopy(cfg["policies"]["dispatch"]["outcomes"][A]),
        scope=["other.py"],
        acceptance_criteria=["Real device"],
    )
    tasks = {}
    for i, issue in enumerate((A, B)):
        tasks[issue] = dict(
            priority=1,
            points=3,
            depends=[],
            resources=[],
            workers=["worker-a"] if i else ["worker-a", "worker-b"],
            criteria=[
                dict(
                    id=f"AC-{i}",
                    title=cfg["policies"]["dispatch"]["outcomes"][issue]["acceptance_criteria"][0],
                    weight=40 if i else 60,
                    proof="device" if i else "product",
                )
            ],
        )
    c = cfg["policies"]["outcome_control"] = dict(
        version="1.0",
        milestone="v1",
        baseline="b1",
        candidate=SHA,
        reviewing=False,
        concurrency=2,
        tasks=tasks,
        batches=[],
    )
    return cfg, c


def workers():
    return [
        dict(
            worker=n,
            registration="enabled",
            quota=dict(state="known", remaining_percent=q),
            counts={},
        )
        for n, q in [("worker-a", 90), ("worker-b", 80)]
    ]


def batch(n, issue=A, **kw):
    return dict(
        dict(
            id=f"batch-{n}",
            issue=issue,
            spent=1,
            remaining=4,
            kind="delivery",
            bug=None,
            decisions=[],
        ),
        **kw,
    )


def accept(i, env="ci"):
    return dict(id=f"AC-{i}", result="accepted", sha=SHA, evidence="check-101", environment=env)


def test_projection_stale_release_and_revocation():
    cfg, c = setup()
    c["batches"] = [batch(1, decisions=[accept(0)]), batch(2, B, decisions=[accept(1, "device")])]
    assert not validate_project_config(cfg)
    schema = json.loads((Path(__file__).parents[1] / "schemas/project.schema.json").read_text())
    Draft202012Validator(schema).validate(cfg)
    assert project_state(cfg["policies"])["percent"] == 100
    c["candidate"] = "b" * 40
    view = project_state(cfg["policies"])
    assert view["percent"] == 60 and view["items"][B]["stale"] == ["AC-1"]
    c["batches"].append(batch(3, decisions=[accept(0) | {"result": "revoked"}]))
    assert project_state(cfg["policies"])["accepted"] == 0
    for t in c["tasks"].values():
        t["criteria"][0]["weight"] = None
    assert project_state(cfg["policies"])["percent"] is None


@pytest.mark.parametrize(
    "case", ["cycle", "duplicate", "fake", "partial", "repeat", "foreign", "title"]
)
def test_invalid_baseline(case):
    cfg, c = setup()
    a, b = c["tasks"].values()
    if case == "cycle":
        a["depends"], b["depends"] = [B], [A]
    if case == "duplicate":
        b["criteria"][0]["id"] = "AC-0"
    if case == "partial":
        a["criteria"][0]["weight"] = None
    if case == "fake":
        c["batches"] = [batch(1, decisions=[accept(0, "simulation")])]
    if case == "repeat":
        c["batches"] = [batch(1), batch(1)]
    if case == "foreign":
        c["batches"] = [batch(1, decisions=[accept(1)])]
    if case == "title":
        a["criteria"][0]["title"] = "weaker"
    assert validate_project_config(cfg)


def test_auto_drift_and_recovery():
    cfg, c = setup()
    c["batches"] = [batch(i, kind="failure", bug="bug1", remaining=i) for i in range(3)]

    def row():
        return project_state(cfg["policies"])["items"][A]

    assert set(row()["alerts"]) == {"stalled", "forecast_rises", "failures"}
    assert row()["reason"] == "replan"
    c["batches"].append(batch(4, kind="replan"))
    assert row()["reason"] == "repair"
    c["batches"].append(batch(5, kind="fixed", bug="bug1"))
    assert row()["reason"] == "resume"
    c["batches"] += [batch(i, kind="simulation") for i in range(6, 9)]
    assert "simulation_rounds" in row()["alerts"]


def test_scarcity_accounts_conflict_and_dependency():
    cfg, c = setup()
    registry = agent_registry()

    def plan():
        return recommend(cfg, [], registry, workers())["items"]

    assert plan()[B]["worker"] == "worker-a" and plan()[A]["worker"] == "worker-b"
    registry["agents"][2]["account_id"] = registry["agents"][1]["account_id"]
    assert sum("worker" in r for r in plan().values()) == 1
    registry = agent_registry()
    c["tasks"][A]["resources"] = c["tasks"][B]["resources"] = ["schema"]
    assert "conflict" in [r["reason"] for r in plan().values()]
    c["tasks"][B]["depends"] = [A]
    assert plan()[B]["reason"] == "dependency"
    c["batches"].append(batch(1, decisions=[accept(0)]))
    cfg["policies"]["dispatch"]["outcomes"][A]["state"] = "accepted"
    assert plan()[B]["worker"] == "worker-a" and plan()[B]["manual_review"]
    c["reviewing"] = True
    assert all(r["reason"] == "review" for r in plan().values())


def test_unverified_heartbeat_excludes_managed_recommendation():
    cfg, control = setup()
    control["tasks"][B]["priority"] = 0
    people = workers()
    people[0]["heartbeat"] = {"freshness": "stale", "availability": "online"}
    people[1]["heartbeat"] = {"freshness": "fresh", "availability": "offline"}
    result = recommend(cfg, [], agent_registry(), people)
    assert all("worker" not in item for item in result["items"].values())
    people[0]["heartbeat"]["freshness"] = "fresh"
    assert recommend(cfg, [], agent_registry(), people)["items"][B]["worker"] == "worker-a"


def test_quota_replay():
    low = [
        dict(
            worker=str(i),
            registration="enabled",
            quota=dict(state="known", value=5),
            latest=dict(state="active"),
            counts={"active": 1},
        )
        for i in range(2)
    ]
    assert [x["suggested_worker"] for x in suggest_schedule(low + workers())["reassign"]] == [
        "worker-a",
        "worker-b",
    ]
    assert (
        len(
            suggest_schedule(workers(), accounts={"worker-a": "shared", "worker-b": "shared"})[
                "available"
            ]
        )
        == 1
    )


def test_published_packet_claim_and_stale_revision():
    cfg, c = setup()
    client = FakeGitHubClient()
    install(client, cfg)
    adapter = GitHubProjectAdapter(client, PROJECT_REPOSITORY)
    adapter.publish_assignment(assignment_packet(), actor_credential=LEADER_CREDENTIAL)
    who = dict(is_leader=False, agent_id="worker-a", project_id=cfg["project_id"])
    assert _candidate(adapter, who)[0] == "would_claim"
    events = adapter.read_events()
    assert "worker" not in recommend(cfg, events, agent_registry(), workers())["items"][B]
    c["baseline"] = "b2"
    install(client, cfg)
    with pytest.raises(PolicyViolation, match="stale"):
        _candidate(adapter, who)


@pytest.mark.parametrize(
    "case", ["paused", "reviewing", "drift", "worker", "dependency", "no-plan"]
)
def test_rejection_before_publication(case):
    cfg, c = setup()
    if case == "paused":
        cfg["policies"]["dispatch"]["paused"] = True
    if case == "reviewing":
        c["reviewing"] = True
    if case == "drift":
        c["batches"] = [batch(1), batch(2)]
    if case == "worker":
        c["tasks"][A]["workers"] = []
    if case == "dependency":
        c["tasks"][A]["depends"] = [B]
    if case == "no-plan":
        del cfg["policies"]["dispatch"], cfg["policies"]["outcome_control"]
    client = FakeGitHubClient()
    install(client, cfg)
    with pytest.raises(PolicyViolation):
        gate(cfg, assignment_packet(), [], agent_registry())
    with pytest.raises(PolicyViolation):
        GitHubProjectAdapter(client, PROJECT_REPOSITORY).publish_assignment(
            assignment_packet(), actor_credential=LEADER_CREDENTIAL
        )
    assert not client.put_count and not client.comments


def test_cli_gsd_and_goals(tmp_path, capsys):
    cfg, c = setup()

    def write(name, value):
        f = tmp_path / name
        f.write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf8")
        return str(f)

    p = write("project.json", cfg)
    write("STATE.md", "---\nmilestone: v1\n---\n")
    write("ROADMAP.md", "### Phase 1: Done\n**Requirements:** AC-0, AC-1\n")
    write(
        "REQUIREMENTS.md",
        "\n".join(
            f"- [x] **{t['criteria'][0]['id']}**: {t['criteria'][0]['title']}"
            for t in c["tasks"].values()
        ),
    )
    args = ["--project", p, "--planning", str(tmp_path)]
    assert main(["leader", "gsd", *args]) == 0
    assert json.loads(capsys.readouterr().out)["disagreement"] == ["AC-0", "AC-1"]
    assert main(["leader", "goal", *args]) == 0
    assert capsys.readouterr().out.startswith("/goal MADK")
    assert (
        main(["leader", "goal", *args, "--packet", write("packet.json", assignment_packet())]) == 0
    )
    assert "AC-0" in capsys.readouterr().out
    assert (
        main(
            [
                "leader",
                "plan",
                "--project",
                p,
                "--registry",
                write("agents.json", agent_registry()),
                "--workers",
                write("workers.json", {"workers": workers()}),
                "--events",
                write("events.jsonl", ""),
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["execution_authorized"] is False


def test_bound_runtime_rechecks_at_start():
    from madk_core.engine import ProtocolEngine
    from madk_core.enums import SessionStatus
    from madk_core.models import Account, ProjectAgent, ProjectRuntime, Session

    engine = ProtocolEngine()
    cfg, c = setup()
    p = cfg["project_id"]
    engine.register_project(ProjectRuntime(p, "leader-a"))
    engine.add_account(Account("acct", "codex", "test", "local"))
    engine.add_member(ProjectAgent(p, "worker-a", "acct", "Test"))
    engine.register_session(
        Session("s", p, "worker-a", "acct", SessionStatus.ACTIVE), actor_id="worker-a"
    )

    def bind():
        engine.bind_outcomes(cfg, actor_id="leader-a")

    bind()
    task = engine.create_assignment(
        project_id=p,
        issue_ref=A,
        agent_id="worker-a",
        session_id="s",
        points=3,
        actor_id="leader-a",
    )
    engine.reserve_assignment(task.assignment_id, actor_id="leader-a")
    cfg["policies"]["dispatch"]["paused"] = True
    bind()
    with pytest.raises(PolicyViolation, match="paused"):
        engine.start_assignment(task.assignment_id, actor_id="worker-a")
    assert not engine.leases
    cfg["policies"]["dispatch"]["paused"] = False
    bind()
    lease = engine.start_assignment(task.assignment_id, actor_id="worker-a")
    assert lease.assignment_id == task.assignment_id


def test_record_is_append_only_proposal(tmp_path, capsys):
    cfg, c = setup()
    source = tmp_path / "project.json"
    source.write_text(json.dumps(cfg))
    item = tmp_path / "batch.json"
    item.write_text(json.dumps(batch(1, decisions=[accept(0)])))
    out = tmp_path / "proposal.json"
    args = [
        "leader",
        "record",
        "--project",
        str(source),
        "--batch",
        str(item),
        "--baseline",
        "b1",
        "--output",
        str(out),
    ]
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["after"]["percent"] == 60
    assert json.loads(source.read_text()) == cfg
    assert main(args) == 2
    args[3] = str(out)
    args[-1] = str(tmp_path / "retry.json")
    assert main(args) == 0
    assert json.loads(Path(args[-1]).read_text()) == json.loads(out.read_text())
    item.write_text(json.dumps(batch(1, spent=5)))
    args[-1] = str(tmp_path / "conflict.json")
    assert main(args) == 2 and not Path(args[-1]).exists()


def test_control_requires_dispatch_but_legacy_read_is_supported():
    cfg, _ = setup()
    schema = json.loads((Path(__file__).parents[1] / "schemas/project.schema.json").read_text())
    validator = Draft202012Validator(schema)
    del cfg["policies"]["dispatch"]
    assert validate_project_config(cfg) and not validator.is_valid(cfg)
    del cfg["policies"]["outcome_control"]
    assert not validate_project_config(cfg) and validator.is_valid(cfg)


def test_started_reservation_counts_toward_account_and_project_limits():
    cfg, control = setup()
    client = FakeGitHubClient()
    install(client, cfg)
    adapter = GitHubProjectAdapter(client, PROJECT_REPOSITORY)
    packet = dict(assignment_packet(), assignment_type="reserved")
    adapter.publish_assignment(packet, actor_credential=LEADER_CREDENTIAL)
    history = adapter.read_events()

    def second():
        return recommend(cfg, history, agent_registry(), workers())["items"][B]

    assert second()["worker"] == "worker-a"
    history.append(dict(history[0], event_type="assignment.started", payload={}))
    assert second()["reason"] == "account occupied"
    control["tasks"][B]["workers"] = ["worker-b"]
    assert second()["worker"] == "worker-b"
    control["concurrency"] = 1
    assert second()["reason"] == "concurrency limit"


def test_path_overlap_concurrency_and_recommendations():
    cfg, c = setup()
    rules = cfg["policies"]["dispatch"]["outcomes"]
    rules[B]["scope"] = ["SRC/"]

    def rows():
        return recommend(cfg, [], agent_registry(), workers())["items"]

    assert rows()[A]["reason"] == "conflict"
    rules[B]["scope"] = ["src/query.py"]
    c["concurrency"] = 1
    assert rows()[A]["reason"] == "concurrency"
    c["tasks"][A]["priority"] = 0
    assert rows()[B]["reason"] == "concurrency"


def test_example_planning_mapping(capsys):
    root = Path(__file__).resolve().parents[1]
    args = [
        "--project",
        str(root / "examples/leader/project.json"),
        "--planning",
        str(root / "examples/leader/planning"),
    ]
    assert main(["leader", "gsd", *args]) == 0
    result = json.loads(capsys.readouterr().out)
    assert len(result["phases"]) == 7 and not result["changed"]
    assert main(["leader", "goal", *args]) == 0
    assert "当前暂停" in capsys.readouterr().out


def test_device_requires_device_receipt():
    cfg, c = setup()
    c["batches"] = [batch(1, B, decisions=[accept(1)])]
    assert validate_project_config(cfg)


def test_cli_and_overview_share_the_same_acceptance_snapshot(tmp_path, capsys):
    from test_overview_github import Reads

    from madk_core.overview.github import github_snapshot

    cfg, control = setup()
    control["batches"] = [
        batch(1, decisions=[accept(0)]),
        batch(2, B, decisions=[accept(1, "device")]),
    ]
    control["candidate"] = "b" * 40
    client = FakeGitHubClient()
    install(client, cfg)
    source = tmp_path / "project.json"
    source.write_text(json.dumps(cfg), encoding="utf-8")
    assert main(["leader", "status", "--project", str(source)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report == github_snapshot(Reads(client), PROJECT_REPOSITORY)["outcomes"]
    assert report["accepted"] == 1 and report["percent"] == 60
    assert report["release_missing"] == ["AC-1"] and not report["execution_authorized"]


def test_overview_projection_has_no_secrets_or_worker_allowlist():
    from test_overview_github import Reads

    from madk_core.overview.github import github_snapshot

    cfg, c = setup()
    client = FakeGitHubClient()
    install(client, cfg)
    GitHubProjectAdapter(client, PROJECT_REPOSITORY).publish_assignment(
        assignment_packet(), actor_credential=LEADER_CREDENTIAL
    )
    report = github_snapshot(Reads(client), PROJECT_REPOSITORY)["outcomes"]
    assert report["items"][A]["reason"] == "occupied"
    assert report["release_missing"] == ["AC-1"]
    assert "worker-a" not in str(report) and assignment_packet()["goal"] not in str(report)


def test_competing_account_and_path_cannot_publish():
    cfg, c = setup()
    client = FakeGitHubClient()
    install(client, cfg)
    adapter = GitHubProjectAdapter(client, PROJECT_REPOSITORY)
    packet = assignment_packet()
    adapter.publish_assignment(packet, actor_credential=LEADER_CREDENTIAL)
    other = dict(
        packet,
        assignment_id="asg_different",
        branch="other",
        issue_ref=B,
        scope=["other.py"],
        acceptance_criteria=["Real device"],
    )
    with pytest.raises(PolicyViolation, match="account occupied"):
        gate(cfg, other, adapter.read_events(), agent_registry())
    c["tasks"][B]["workers"] = ["worker-b"]
    c["tasks"][A]["resources"] = c["tasks"][B]["resources"] = ["contract"]
    other["preferred_worker_agent_id"] = "worker-b"
    with pytest.raises(PolicyViolation, match="overlapping"):
        gate(cfg, other, adapter.read_events(), agent_registry())
    assert len(adapter.read_events()) == 1


def test_alias_busy_even_if_heartbeat_expired():
    cfg, _ = setup()
    people = workers()
    registry = agent_registry()
    registry["agents"][2]["account_id"] = registry["agents"][1]["account_id"]
    people[0].update(counts={"active": 1}, heartbeat={"freshness": "stale"})
    rows = recommend(cfg, [], registry, people)["items"]
    assert not any("worker" in r for r in rows.values())
    people[0]["registration"] = "disabled"
    assert not any("worker" in r for r in recommend(cfg, [], registry, people)["items"].values())
    people[0]["counts"] = {}
    assert recommend(cfg, [], registry, people)["items"][A]["worker"] == "worker-b"


def test_free_account_before_displacing_high_priority():
    cfg, c = setup()
    c["tasks"][A]["priority"] = 0
    c["tasks"][B]["workers"].append("worker-b")
    rows = recommend(cfg, [], agent_registry(), workers())["items"]
    assert rows[A]["worker"] == "worker-a" and rows[B]["worker"] == "worker-b"
    c["tasks"][B]["workers"].pop()
    rows = recommend(cfg, [], agent_registry(), workers())["items"]
    assert rows[A]["worker"] == "worker-b" and rows[B]["worker"] == "worker-a"


def test_stale_proofs_and_revalidation_affect_drift():
    cfg, c = setup()
    old = accept(1, "device") | {"sha": "b" * 40}
    c["batches"] = [batch(1, B), batch(2, B, decisions=[old])]
    view = project_state(cfg["policies"])
    assert view["percent"] == 0 and view["items"][B]["alerts"] == ["stalled"]
    c["batches"].append(batch(3, B, decisions=[accept(1, "device")]))
    view = project_state(cfg["policies"])
    assert view["percent"] == 40 and view["items"][B]["alerts"] == []


@pytest.mark.parametrize(
    "quota", [{"state": "known"}, {"state": "known", "hint": "verify", "value": 95}]
)
def test_missing_verified_value_is_never_capacity(quota):
    people = workers()
    people[0]["quota"] = quota
    result = suggest_schedule(people)
    assert result["verify"][0]["worker"] == "worker-a"
    assert [r["worker"] for r in result["available"]] == ["worker-b"]


def test_cli_repair_replay_and_supervised_admission(tmp_path, capsys):
    cfg, c = setup()
    c["concurrency"] = 1

    def write(name, obj):
        path = tmp_path / name
        path.write_text(json.dumps(obj), encoding="utf8")
        return str(path)

    project_file = write("baseline.json", cfg)
    people = write("workers.json", {"workers": workers()})
    registry = write("agents.json", agent_registry())
    events = tmp_path / "events.jsonl"
    events.touch()

    def invoke(action, *args):
        assert main(["leader", action, "--project", project_file, *args]) == 0
        return json.loads(capsys.readouterr().out)

    def record(item):
        nonlocal project_file
        target = str(tmp_path / (item["id"] + ".json"))
        result = invoke(
            "record", "--baseline", "b1", "--batch", write("input.json", item), "--output", target
        )
        assert result["proposal_only"]
        project_file = target  # Simulate review of the local proposal.
        return invoke("status")

    def plan():
        result = invoke(
            "plan", "--registry", registry, "--workers", people, "--events", str(events)
        )
        assert not result["execution_authorized"]
        return result["items"]

    assert plan()[B]["worker"] == "worker-a"
    assert record(batch(1, kind="failure", bug="bug1"))["items"][A]["reason"] == "repair"
    assert plan()[B]["worker"] == "worker-a"
    result = record(batch(2, kind="fixed", bug="bug1"))
    assert result["percent"] == 0 and result["items"][A]["reason"] == "resume"
    assert plan()[A]["worker"] == "worker-a"
    client = FakeGitHubClient()
    install(client, json.loads(Path(project_file).read_text()))
    adapter = GitHubProjectAdapter(client, PROJECT_REPOSITORY)
    adapter.publish_assignment(assignment_packet(), actor_credential=LEADER_CREDENTIAL)
    events.write_text("".join(json.dumps(e) + "\n" for e in adapter.read_events()), encoding="utf8")
    assert plan()[A]["reason"] == "occupied" and "worker" not in plan()[B]
    identity = {"is_leader": False, "agent_id": "worker-a", "project_id": cfg["project_id"]}
    assert _candidate(adapter, identity)[0] == "would_claim"
    assert record(batch(3, decisions=[accept(0)]))["percent"] == 60
    assert record(batch(4, decisions=[accept(0) | {"result": "revoked"}]))["percent"] == 0


def test_transitive_dependency_revocation_blocks_publication():
    cfg, c = setup()
    ancestor = A.split("#")[0] + "#100"
    rules = cfg["policies"]["dispatch"]["outcomes"]
    rules[ancestor] = dict(deepcopy(rules[A]), state="accepted", scope=["prior.py"])
    rules[B]["state"] = "accepted"
    c["tasks"][ancestor] = deepcopy(c["tasks"][A])
    c["tasks"][ancestor]["criteria"][0]["id"] = "AC-2"
    c["tasks"][B]["depends"] = [ancestor]
    c["tasks"][A]["depends"] = [B]
    c["batches"] = [
        batch(1, ancestor, decisions=[accept(2)]),
        batch(2, B, decisions=[accept(1, "device")]),
    ]
    packet = dict(assignment_packet(), dependencies=[B])
    assert gate(cfg, packet, [], agent_registry())["manual_review"]
    c["batches"].append(batch(3, ancestor, decisions=[accept(2) | {"result": "revoked"}]))
    rows = recommend(cfg, [], agent_registry(), workers())["items"]
    assert rows[B]["reason"] == "reconcile"
    assert rows[A]["reason"] == "dependency" and "worker" not in rows[A]
    with pytest.raises(PolicyViolation, match="dependency"):
        gate(cfg, packet, [], agent_registry())
