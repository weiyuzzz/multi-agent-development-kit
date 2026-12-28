"""Offline cross-component evidence for #19. No live release is asserted."""

import pytest

from madk_core.engine import ProtocolEngine
from madk_core.enums import AccountStatus, AssignmentStatus, SessionStatus
from madk_core.errors import PolicyViolation
from madk_core.models import Account, ProjectAgent, ProjectRuntime, Session
from madk_core.usage_index import UsageIndex

NOW = "2026-12-13T23:00:00Z"


def task(engine, project, number):
    return engine.create_assignment(
        project_id=project,
        issue_ref=f"demo/{project}#{number}",
        agent_id=f"worker-{project}",
        session_id=f"session-{project}",
        points=3,
        acceptance_criteria=["review"],
        actor_id=f"leader-{project}",
    )


def replay(engine, index, project):
    events = [e.to_dict() for e in engine.events if e.project_id == project]
    index.ingest(project, enumerate(events, 1), through_revision=len(events), synced_at=NOW)


def usage(index):
    rows = index.report(generated_at=NOW)["usage"]["active_usage"]
    return sorted((r["project_id"], r["lease_id"]) for r in rows)


def test_parallel_leases_survive_offline_index_unknown_and_suspension(tmp_path):
    engine = ProtocolEngine()
    engine.add_account(Account("shared", "codex", "synthetic", "demo-account"))
    database = tmp_path / "projection.db"
    index = UsageIndex(database)
    expected = []
    active = {}
    for project in ("alpha", "beta"):
        leader = f"leader-{project}"
        worker = f"worker-{project}"
        engine.register_project(ProjectRuntime(project, leader))
        engine.add_member(ProjectAgent(project, worker, "shared", worker))
        engine.register_session(
            Session(f"session-{project}", project, worker, "shared", status=SessionStatus.ACTIVE),
            actor_id=worker,
        )
        active[project] = task(engine, project, 1)
        lease = engine.start_assignment(active[project].assignment_id, actor_id=leader)
        expected.append((project, lease.lease_id))
        replay(engine, index, project)
    assert usage(index) == expected

    reserved = task(engine, "alpha", 2)
    engine.reserve_assignment(reserved.assignment_id, actor_id="leader-alpha")
    extra = task(engine, "alpha", 3)
    with pytest.raises(PolicyViolation):
        engine.reserve_assignment(extra.assignment_id, actor_id="leader-alpha")
    with pytest.raises(PolicyViolation):
        engine.start_assignment(extra.assignment_id, actor_id="leader-alpha")
    assert extra.status == AssignmentStatus.READY

    index.mark_unavailable("alpha")
    engine.mark_session_unknown("session-alpha", actor_id="system")
    assert reserved.status == AssignmentStatus.RESERVED
    assert active["alpha"].status == AssignmentStatus.ACTIVE
    assert (
        sorted((x.project_id, x.lease_id) for x in engine.get_active_leases_for_account("shared"))
        == expected
    )
    index = UsageIndex(database)
    assert usage(index) == expected
    assert {row["project_id"]: row["status"] for row in index.report(generated_at=NOW)["projects"]}[
        "alpha"
    ] == "offline"

    engine.request_account_suspension("shared")
    assert engine.accounts["shared"].status == AccountStatus.SUSPENDING
    report = engine.handoff(
        active["beta"].assignment_id,
        actor_id="worker-beta",
        checkpoint_commit="b" * 40,
        checkpoint_pushed=True,
        completed=["synthetic change"],
        remaining=["review"],
        changed_files=["demo"],
        tests_run=[{"command": "test", "result": "passed"}],
    )
    engine.confirm_handoff(
        report.handoff_id, actor_id="leader-beta", stopped_session=report.from_session_id,
        checkpoint=report.checkpoint_commit,
    )
    with pytest.raises(PolicyViolation):
        engine.finalize_account_suspension("shared")
    # Old projection still holds both until it sees the project event.
    assert usage(index) == expected
    for project in ("beta", "alpha", "alpha", "beta"):
        replay(engine, index, project)
    assert usage(index) == expected[:1]
    assert [lease.lease_id for lease in engine.get_active_leases_for_account("shared")] == [
        expected[0][1]
    ]
