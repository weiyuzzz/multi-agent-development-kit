"""Supervised authority, migration and capacity regression tests for #297."""

import json
from copy import deepcopy
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from test_github_adapter import (
    LEADER_CREDENTIAL,
    PROJECT_REPOSITORY,
    WORKER_CREDENTIAL,
    FakeGitHubClient,
    agent_registry,
    assignment_packet,
    handoff_report,
)
from test_leader_outcomes import A, B, setup, workers
from test_outcome_context import install
from test_overview_github import Reads

from madk_core import github_cli
from madk_core.cli import main
from madk_core.decisions import gate, occupied, recommend
from madk_core.engine import ProtocolEngine
from madk_core.enums import SessionStatus
from madk_core.errors import PolicyViolation
from madk_core.github_adapter import GitHubProjectAdapter
from madk_core.leader_status import _ownership
from madk_core.models import Account, ProjectAgent, ProjectRuntime, Session, acceptance_checklist
from madk_core.overview.github import github_snapshot
from madk_core.worker_host.claim import _candidate

LEADER = {"actor_credential": LEADER_CREDENTIAL}


def adapter_for(cfg):
    client = FakeGitHubClient()
    install(client, cfg)
    return GitHubProjectAdapter(client, PROJECT_REPOSITORY)


def other():
    return dict(
        assignment_packet(),
        assignment_id="asg_other",
        issue_ref=B,
        branch="other",
        scope=["other.py"],
        acceptance_criteria=["Real device"],
    )


@pytest.fixture
def pending():
    cfg, _ = setup()
    adapter = adapter_for(cfg)
    packet = assignment_packet()
    adapter.publish_assignment(packet, **LEADER)
    report = handoff_report() | {"acceptance_checklist": acceptance_checklist(packet)}
    adapter.register_session(report["from_session_id"], actor_credential=WORKER_CREDENTIAL)
    adapter.publish_handoff(report, actor_credential=WORKER_CREDENTIAL)
    return (
        cfg,
        adapter,
        dict(
            handoff_id=report["handoff_id"],
            stopped_session=report["from_session_id"],
            checkpoint=report["checkpoint_commit"],
            **LEADER,
        ),
    )


@pytest.mark.parametrize(
    ("supplied", "remote"),
    [
        ("a" * 7, "a" * 40),
        ("a" * 39, "a" * 40),
        ("a" * 40, "a" * 64),
        ("a" * 63, "a" * 64),
        ("A" * 40, "A" * 40),
    ],
)
def test_rejected_checkpoint_allows_same_handoff_to_be_corrected(supplied, remote):
    cfg, _ = setup()
    adapter = adapter_for(cfg)
    packet = assignment_packet()
    adapter.publish_assignment(packet, **LEADER)
    report = handoff_report() | {
        "acceptance_checklist": acceptance_checklist(packet),
        "checkpoint_commit": supplied,
    }
    session = report["from_session_id"]
    adapter.register_session(session, actor_credential=WORKER_CREDENTIAL)
    client = adapter.client
    client.commit_sha = client.branch_head_sha = remote
    before = deepcopy((client.files, client.comments, client.put_count))
    with pytest.raises(PolicyViolation, match="checkpoint"):
        adapter.publish_handoff(report, actor_credential=WORKER_CREDENTIAL)
    assert (client.files, client.comments, client.put_count) == before
    assert not client.compare_calls
    assert occupied(cfg, adapter.read_events(), agent_registry())

    checkpoint = remote.lower()
    client.commit_sha = client.branch_head_sha = checkpoint
    report["checkpoint_commit"] = checkpoint
    for _ in range(2):
        result = adapter.publish_handoff(report, actor_credential=WORKER_CREDENTIAL)
        assert result["checkpoint_verified"]
        assert adapter.get_handoff_report(report["handoff_id"]) == report
    assert occupied(cfg, adapter.read_events(), agent_registry())
    for _ in range(2):
        assert adapter.release_handoff(
            report["handoff_id"], stopped_session=session, checkpoint=checkpoint, **LEADER
        )["lease_released"]
    assert len(client.comments) == 2
    assert [event["event_type"] for event in adapter.read_events()] == [
        "assignment.created", "session.registered", "assignment.handed_off", "lease.released",
    ]


def test_handoff_requires_explicit_release_and_replay(pending):
    cfg, adapter, args = pending

    def status():
        return _ownership(
            adapter.read_events(), cfg["project_id"], "leader-a", agent_registry(), 10
        )

    history = adapter.read_events()
    assert status()["awaiting_review"]["items"]
    assert occupied(cfg, history, agent_registry())
    who = {"is_leader": False, "agent_id": "worker-a", "project_id": cfg["project_id"]}
    assert _candidate(adapter, who)[0] == "idle"
    with pytest.raises(PolicyViolation):
        gate(cfg, assignment_packet(), history, agent_registry(), starting=True)
    with pytest.raises(PolicyViolation, match="account occupied"):
        gate(cfg, other(), history, agent_registry())
    assert "worker" not in recommend(cfg, history, agent_registry(), workers())["items"][B]
    assert adapter.release_handoff(**args)["lease_released"]
    assert adapter.release_handoff(**args)["lease_released"]
    released = adapter.read_events()
    assert len(released) == len(history) + 1
    assert not occupied(cfg, released, agent_registry())
    assert not status()["awaiting_review"]["items"]
    assert not gate(cfg, other(), released, agent_registry())["execution_authorized"]
    view = github_snapshot(Reads(adapter.client), PROJECT_REPOSITORY)
    assert view["assignments"][0]["lease_status"] == "released"
    assert view["outcomes"]["items"][A]["reason"] != "occupied"
    for key in ("stopped_session", "checkpoint_commit", "handoff_id"):
        invalid = deepcopy(released)
        invalid[-1]["payload"][key] = "changed"
        with pytest.raises(PolicyViolation):
            occupied(cfg, invalid, agent_registry())


@pytest.mark.parametrize("fault", ["actor", "session", "sha", "drift", "comment"])
def test_unconfirmed_handoff_keeps_capacity(pending, fault):
    cfg, adapter, args = pending
    before = adapter.read_events()
    if fault == "actor":
        args["actor_credential"] = WORKER_CREDENTIAL
    if fault == "session":
        args["stopped_session"] = "wrong-session"
    if fault == "sha":
        args["checkpoint"] = "b" * 40
    if fault == "drift":
        adapter.client.branch_head_sha = "b" * 40
    if fault == "comment":
        adapter.client.comments.clear()
    with pytest.raises(PolicyViolation):
        adapter.release_handoff(**args)
    assert adapter.read_events() == before
    assert occupied(cfg, before, agent_registry())


def test_downgrade_cannot_reenable_claim_or_new_dispatch():
    cfg, _ = setup()
    adapter = adapter_for(cfg)
    packet = assignment_packet()
    adapter.publish_assignment(packet, **LEADER)
    who = {"is_leader": False, "agent_id": "worker-a", "project_id": cfg["project_id"]}
    original = deepcopy(cfg)
    del cfg["policies"]["outcome_control"]
    install(adapter.client, cfg)
    for packet_to_check, starting in [(packet, True), (other(), False)]:
        with pytest.raises(PolicyViolation, match="baseline"):
            gate(cfg, packet_to_check, adapter.read_events(), agent_registry(), starting=starting)
    with pytest.raises(PolicyViolation, match="baseline"):
        _candidate(adapter, who)
    before = adapter.client.put_count
    with pytest.raises(PolicyViolation, match="baseline"):
        adapter.publish_assignment(packet, **LEADER)
    assert adapter.client.put_count == before
    install(adapter.client, original)
    assert _candidate(adapter, who)[0] == "would_claim"


def runtime(bound=True):
    cfg, control = setup()
    p = cfg["project_id"]
    engine = ProtocolEngine()
    engine.register_project(ProjectRuntime(p, "leader-a"))
    engine.add_account(Account("acct", "codex", "test", "local"))
    engine.add_member(ProjectAgent(p, "worker-a", "acct", "Test"))
    engine.register_session(
        Session("s", p, "worker-a", "acct", SessionStatus.ACTIVE), actor_id="worker-a"
    )
    if bound:
        engine.bind_outcomes(cfg, actor_id="leader-a")
    args = {"project_id": p, "issue_ref": A, "agent_id": "worker-a", "session_id": "s", "points": 3}
    return cfg, control, engine, args


@pytest.mark.parametrize("bound", [True, False])
def test_only_current_leader_delegates_and_only_bound_actors_start(bound):
    _, _, engine, args = runtime(bound)
    before = len(engine.events)
    with pytest.raises(PolicyViolation):
        engine.create_assignment(**args, actor_id="worker-a")
    assert not engine.assignments and len(engine.events) == before
    task = engine.create_assignment(**args, actor_id="leader-a")
    before = len(engine.events)
    with pytest.raises(PolicyViolation):
        engine.reserve_assignment(task.assignment_id, actor_id="worker-a")
    with pytest.raises(PolicyViolation):
        engine.start_assignment(task.assignment_id, actor_id="worker-b")
    assert not engine.leases and task.status.value == "ready" and len(engine.events) == before
    engine.reserve_assignment(task.assignment_id, actor_id="leader-a")
    with pytest.raises(PolicyViolation):
        engine.start_assignment(task.assignment_id, actor_id="worker-b")
    assert not engine.leases and task.status.value == "reserved"
    engine.start_assignment(task.assignment_id, actor_id="worker-a")


@pytest.mark.parametrize("block", ["none", "paused", "dependency", "strict", "baseline", "drift"])
def test_review_exception_only_for_valid_existing_reservation(block):
    cfg, control, engine, args = runtime()
    task = engine.create_assignment(**args, actor_id="leader-a")
    engine.reserve_assignment(task.assignment_id, actor_id="leader-a")
    control["reviewing"] = True
    if block == "paused":
        cfg["policies"]["dispatch"]["paused"] = True
    if block == "dependency":
        control["tasks"][A]["depends"] = [B]
    if block == "strict":
        control["allow_reserved_during_review"] = False
    if block == "baseline":
        control["baseline"] = "changed"
    if block == "drift":
        cfg["policies"]["dispatch"]["outcomes"][A]["stalled"] = 2
    engine.bind_outcomes(cfg, actor_id="leader-a")
    with pytest.raises(PolicyViolation):
        engine.create_assignment(**dict(args, issue_ref=B), actor_id="leader-a")

    def resume():
        engine.start_assignment(task.assignment_id, actor_id="worker-a", leader_reviewing_pr=True)

    if block == "none":
        resume()
        assert task.status.value == "active"
    else:
        with pytest.raises(PolicyViolation):
            resume()
        assert task.status.value == "reserved" and not engine.leases


def test_delivery_target_drives_conflicts_in_both_directions():
    cfg, control = setup()
    repo = "acme/other"
    target = repo + "#99"
    cfg["repositories"].append(dict(cfg["repositories"][0], full_name=repo, role="secondary"))
    tasks = control["tasks"]
    tasks[target] = tasks.pop(B)
    tasks[target]["workers"] = ["worker-b"]
    rules = cfg["policies"]["dispatch"]["outcomes"]
    rules[target] = rules.pop(B)
    rules[target]["scope"] = ["SRC/"]
    first = dict(assignment_packet(), delivery_repository=repo)
    second = dict(other(), issue_ref=target, scope=["SRC/"], preferred_worker_agent_id="worker-b")
    adapter = adapter_for(cfg)
    adapter.publish_assignment(first, **LEADER)
    history = adapter.read_events()
    with pytest.raises(PolicyViolation, match="overlapping"):
        gate(cfg, second, history, agent_registry())
    assert "worker" not in recommend(cfg, history, agent_registry(), workers())["items"][target]
    tasks[A]["delivery_repository"] = repo
    rows = recommend(cfg, [], agent_registry(), workers())["items"]
    assert sum("worker" in row for row in rows.values()) == 1
    with pytest.raises(PolicyViolation):
        gate(cfg, assignment_packet(), [], agent_registry())
    with pytest.raises(PolicyViolation):
        gate(cfg, dict(second, delivery_repository=""), history, agent_registry())
    assert not gate(
        cfg, dict(second, delivery_repository=A.split("#")[0]), history, agent_registry()
    )["execution_authorized"]


def test_explicit_handoff_cli_and_schema(pending, monkeypatch, capsys):
    _, adapter, args = pending
    monkeypatch.setattr(github_cli, "GitHubClient", lambda *a, **kw: adapter.client)
    monkeypatch.setenv("GITHUB_TOKEN", "test")
    monkeypatch.setenv("MADK_AGENT_CREDENTIAL", LEADER_CREDENTIAL)
    assert (
        main(
            [
                "github",
                "release-handoff",
                "--project-repository",
                PROJECT_REPOSITORY,
                "--handoff-id",
                args["handoff_id"],
                "--stopped-session",
                args["stopped_session"],
                "--checkpoint",
                args["checkpoint"],
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["lease_released"]
    release = adapter.read_events()[-1]
    path = Path(__file__).resolve().parents[1] / "schemas/event.schema.json"
    validator = Draft202012Validator(json.loads(path.read_text(encoding="utf-8")))
    validator.validate(release)
    del release["payload"]["stopped_session"]
    assert not validator.is_valid(release)


def test_handoff_rechecks_branch_before_write(pending, monkeypatch):
    cfg, adapter, args = pending
    before = adapter.read_events()
    append = adapter._append_event

    def race(*a, **kw):
        adapter.client.branch_head_sha = "c" * 40
        return append(*a, **kw)

    monkeypatch.setattr(adapter, "_append_event", race)
    with pytest.raises(PolicyViolation):
        adapter.release_handoff(**args)
    assert adapter.read_events() == before
    assert occupied(cfg, before, agent_registry())


def test_strict_review_signal_without_config_review_flag():
    cfg, control, engine, args = runtime()
    task = engine.create_assignment(**args, actor_id="leader-a")
    engine.reserve_assignment(task.assignment_id, actor_id="leader-a")
    control["allow_reserved_during_review"] = False
    engine.bind_outcomes(cfg, actor_id="leader-a")
    with pytest.raises(PolicyViolation):
        engine.start_assignment(task.assignment_id, actor_id="worker-a", leader_reviewing_pr=True)
    assert not engine.leases and task.status.value == "reserved"
