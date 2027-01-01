"""#54: exercise disposable assignments through host and registry boundaries."""

import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from madk_core.engine import ProtocolEngine
from madk_core.enums import LeaseStatus, SessionStatus
from madk_core.errors import PolicyViolation
from madk_core.event_store import JsonlEventStore
from madk_core.models import Account, OwnershipEvent, ProjectAgent, ProjectRuntime, Session, utc_now
from madk_core.registry_sync import RegistrySync
from madk_core.worker_host.adapters import Offer
from madk_core.worker_host.service import WorkerHost
from madk_core.worker_host.store import HostControl, StateStore


@pytest.fixture
def engine():
    runtime = ProtocolEngine()
    for account in ("shared", "backup"):
        runtime.add_account(Account(account, "demo", account, account))
    for project in ("alpha", "beta"):
        runtime.register_project(ProjectRuntime(project, f"lead-{project}"))
        for worker, account in (("first", "shared"), ("alias", "shared"), ("second", "backup")):
            runtime.add_member(ProjectAgent(project, worker, account, worker))
            runtime.register_session(
                Session(f"{project}-{worker}", project, worker, account, SessionStatus.ACTIVE),
                actor_id=worker,
            )
    return runtime


def assign(engine, project, worker="first", number=1, session=None):
    return engine.create_assignment(
        project_id=project,
        issue_ref=f"demo/{project}#{number}",
        agent_id=worker,
        session_id=session or f"{project}-{worker}",
        points=3,
        acceptance_criteria=["review"],
        actor_id=f"lead-{project}",
    )


def project_views(root, events, stamp):
    sync = RegistrySync(root)
    for project in ("alpha", "beta"):
        rows = [e.to_dict() for e in events if e.project_id == project]
        sync.enqueue(project, list(enumerate(rows, 1)), through_revision=len(rows), synced_at=stamp)
    assert [job["state"] for job in sync.recover()] == ["applied", "applied"]
    return {p: sync.report(p, generated_at=stamp) for p in ("alpha", "beta")}


def test_concurrency_and_unknown_session(engine, tmp_path):
    with pytest.raises(PolicyViolation, match="account"):
        engine.register_session(Session("bad", "alpha", "first", "backup"), actor_id="first")
    with pytest.raises(PolicyViolation, match="Session"):
        assign(engine, "alpha", session="beta-first")
    for p in ("alpha", "beta"):
        engine.start_assignment(assign(engine, p).assignment_id, actor_id="first")
    leases = engine.get_active_leases_for_account("shared")
    assert {lease.project_id for lease in leases} == {"alpha", "beta"}
    for worker in ("first", "alias"):
        duplicate = assign(engine, "alpha", worker, 2)
        with pytest.raises(PolicyViolation, match="Active"):
            engine.start_assignment(duplicate.assignment_id, actor_id=worker)
    reserved = assign(engine, "alpha", number=3)
    engine.reserve_assignment(reserved.assignment_id, actor_id="lead-alpha")
    excess = assign(engine, "alpha", number=4)
    with pytest.raises(PolicyViolation, match="Reserved"):
        engine.reserve_assignment(excess.assignment_id, actor_id="lead-alpha")
    engine.mark_session_unknown("alpha-first", actor_id="lead-alpha")
    with pytest.raises(PolicyViolation, match="must be active"):
        engine.start_assignment(reserved.assignment_id, actor_id="first")
    assert engine.get_active_leases_for_account("shared") == leases
    engine.request_account_suspension("shared")
    assert reserved.status == "cancelled"
    for project in ("alpha", "beta"):
        with pytest.raises(PolicyViolation, match="suspending"):
            assign(engine, project, number=5)
    with pytest.raises(PolicyViolation, match="still holds"):
        engine.finalize_account_suspension("shared")
    views = project_views(tmp_path, engine.events, utc_now())
    for lease in leases:
        (usage,) = views[lease.project_id]["usage"]["active_usage"]
        assert usage["lease_id"] == lease.lease_id
        assert usage["session_id"] == lease.session_id


@pytest.mark.parametrize("source", ["start", "active", "history"])
def test_returned_lease_cannot_release_account(engine, source):
    task = assign(engine, "alpha")
    lease = engine.start_assignment(task.assignment_id, actor_id="first")
    if source == "active":
        (lease,) = engine.get_active_leases_for_account("shared")
    elif source == "history":
        (lease,) = engine.get_leases_for_account("shared")
    engine.request_account_suspension("shared")
    lease.status = LeaseStatus.RELEASED
    with pytest.raises(PolicyViolation, match="still holds"):
        engine.finalize_account_suspension("shared")
    assert engine.accounts["shared"].status == "suspending"
    assert not any(e.event_type == "lease.released" for e in engine.events)


def test_suspension_with_independent_project_histories(engine, tmp_path):
    root = tmp_path / "sync"
    projects = ("alpha", "beta")

    def reconcile(offline=None):
        heads = []
        inbox = RegistrySync(root)
        for project in projects:
            store = JsonlEventStore(tmp_path / project / "events.jsonl")
            events = [e.to_dict() for e in engine.events if e.project_id == project]
            cursor = store.revision
            for revision, row in enumerate(events[cursor:], cursor):
                store.append(row, expected_revision=revision)
            rows = store.read_all()
            assert rows == events
            heads.append((project, len(rows), rows[-1]["event_id"]))
            if project == offline:
                inbox.enqueue_unavailable(project)
            else:
                inbox.enqueue(
                    project, enumerate(rows, 1), through_revision=len(rows), synced_at=utc_now()
                )
        reopened = RegistrySync(root)
        reopened.recover()
        report = reopened.suspension_audit("shared", heads)
        assert report["advisory_only"] is True
        return report

    tasks = [assign(engine, p) for p in projects]
    leases = [engine.start_assignment(t.assignment_id, actor_id="first") for t in tasks]
    reserved = assign(engine, "alpha", number=2)
    engine.reserve_assignment(reserved.assignment_id, actor_id="lead-alpha")
    engine.request_account_suspension("shared")
    assert reserved.status == "cancelled"
    for project in projects:
        with pytest.raises(PolicyViolation, match="suspending"):
            assign(engine, project, number=3)

    for task, counts in zip(tasks, ([1, 1], [0, 1]), strict=True):
        handoff = engine.handoff(
            task.assignment_id, actor_id="first", checkpoint_commit="a" * 40,
            checkpoint_pushed=True, completed=["partial"], remaining=["finish"],
            changed_files=["demo.txt"], tests_run=[{"command": "test", "result": "passed"}],
        )
        report = reconcile()
        assert report["status"] == "blocked"
        assert [p["known_held"] for p in report["projects"]] == counts
        with pytest.raises(PolicyViolation, match="still holds"):
            engine.finalize_account_suspension("shared")
        assert engine.accounts["shared"].status == "suspending"
        engine.confirm_handoff(
            handoff.handoff_id, actor_id=f"lead-{task.project_id}",
            stopped_session=task.session_id, checkpoint=handoff.checkpoint_commit,
        )

    lagging = reconcile(offline="beta")
    assert lagging["status"] == "blocked"
    assert "offline" in lagging["projects"][1]["reasons"]
    assert lagging["projects"][1]["known_held"] == 1
    assert reconcile()["status"] == "review_required"
    assert engine.accounts["shared"].status == "suspending"
    # Confirm each project's own release separately before the admin transition.
    for lease in leases:
        rows = JsonlEventStore(tmp_path / lease.project_id / "events.jsonl").read_all()
        (release,) = [row for row in rows if row["event_type"] == "lease.released"]
        assert release["actor_id"] == f"lead-{lease.project_id}"
        assert release["aggregate_id"] == lease.lease_id
        assert release["payload"]["assignment_id"] == lease.assignment_id
        assert lease.status is LeaseStatus.HELD
    history = engine.get_leases_for_account("shared")
    assert {row.lease_id for row in history} == {lease.lease_id for lease in leases}
    assert all(row.status is LeaseStatus.RELEASED for row in history)
    engine.finalize_account_suspension("shared")
    assert engine.accounts["shared"].status == "suspended"
    assert [e.event_type for e in engine.events if e.aggregate_id == "shared"] == [
        "account.created", "account.suspension_requested", "account.suspended",
    ]


def prompt(view):
    script = Path(__file__).resolve().parents[2] / "docs/e2e-acceptance/quota_prompt.py"
    return subprocess.run(
        [sys.executable, str(script), "alpha", "first"],
        input=json.dumps(view),
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    ).stdout


@pytest.mark.parametrize("percent", [16, 15, 10, 5, 0, None])
def test_quota_drill(engine, tmp_path, percent):
    alpha = assign(engine, "alpha")
    beta = assign(engine, "beta")
    for task in (alpha, beta):
        engine.start_assignment(task.assignment_id, actor_id=task.agent_id)
    observation = OwnershipEvent.create(
        event_type="quota.observed",
        project_id="alpha",
        aggregate_type="account",
        aggregate_id=alpha.account_id,
        actor_id=alpha.agent_id,
        payload={
            "observation_id": "reading",
            "account_id": alpha.account_id,
            "session_id": alpha.session_id,
            "observed_at": utc_now(),
            "source": "synthetic-meter",
            "confidence": "unknown" if percent is None else "measured",
            "remaining_percent": percent,
        },
    )
    events = [*engine.events, observation]
    stamp = utc_now()
    views = project_views(tmp_path / "index", events, stamp)
    # Offline re-delivery after reopening SQLite and reconstruction in a fresh directory.
    assert project_views(tmp_path / "index", events, stamp) == views
    assert project_views(tmp_path / "rebuilt", events, stamp) == views
    for project, other in (("alpha", "beta"), ("beta", "alpha")):
        view = views[project]
        assert other not in json.dumps(view)
        (reading,) = [q for q in view["quotas"] if q["account_id"] == "shared"]
        assert reading["source"] == "synthetic-meter" and reading["value"] == percent
        assert reading["state"] == ("unknown" if percent is None else "known")
        assert reading["confidence"] == observation.payload["confidence"]
        (usage,) = view["usage"]["active_usage"]
        assert (usage["account_id"], usage["agent_id"]) == ("shared", "first")
    message = prompt(views["alpha"])
    print(message.strip())
    if percent is None:
        assert "unknown" in message and "operator" in message and "0%" not in message
    else:
        assert f"{percent}%" in message and "synthetic-meter" in message
        assert ("checkpoint handoff" in message) == (percent <= 15)
    assert prompt(views["beta"]).startswith("STOP")
    assert prompt(dict(views["alpha"], sync={"status": "offline"})).startswith("STOP")
    assert len(engine.get_active_leases_for_account("shared")) == 2
    assert not engine.get_active_leases_for_account("backup")
    assert not engine.handoffs


def test_host_outage_stop_and_handoff(engine, tmp_path, caplog):
    task = assign(engine, "alpha")
    lease = engine.start_assignment(task.assignment_id, actor_id="first")
    store = StateStore(tmp_path / "host")
    control = HostControl(store, task.project_id, task.agent_id)
    host = WorkerHost(control, clock=lambda: 100)
    branch = "feature/alpha"
    offer = Offer(task.project_id, task.assignment_id, task.agent_id, branch, task.agent_id, branch)
    store.offer(offer)
    with host.session():
        host.poll()
        original = control.status(100)["current"]
        assert original["task_id"] == task.assignment_id
        store.set_online(False)
        for attempt in range(1, 5):
            host.poll()
            status = control.status(100)
            assert status["consecutive_errors"] == attempt
            assert status["current"] == original
            assert caplog.text.count("poll failed three times") == int(attempt >= 3)
        store.set_online(True)
        host.poll()
        resumed = control.status(100)
        assert resumed["current"]["run_id"] == original["run_id"]
        assert resumed["current"]["steps_done"] == 1 and resumed["consecutive_errors"] == 0
        assert store.offer(replace(offer, owner="second")) == "conflict"
        host.poll()
        blocked = control.status(100)
        assert blocked["execution_state"] == "blocked"
        assert blocked["current"] == resumed["current"]
        control.request("stop")
        assert host.poll() is False
    stopped = control.status(100)
    assert stopped["online_status"] == "stopped"
    assert stopped["execution_state"] == "checkpointed"
    assert stopped["current"] == blocked["current"]
    assert engine.get_active_leases_for_account("shared") == [lease]
    engine.set_session_status(task.session_id, SessionStatus.ENDED, actor_id="first")
    evidence = {
        "actor_id": "first",
        "checkpoint_commit": "a" * 40,
        "completed": ["mock step"],
        "remaining": ["finish"],
        "changed_files": ["demo.txt"],
        "tests_run": [{"command": "test", "result": "passed"}],
    }
    with pytest.raises(PolicyViolation):
        engine.handoff(task.assignment_id, checkpoint_pushed=False, **evidence)
    assert engine.get_active_leases_for_account("shared") == [lease]
    report = engine.handoff(task.assignment_id, checkpoint_pushed=True, **evidence)
    assert report.from_session_id == task.session_id
    assert engine.get_active_leases_for_account("shared") == [lease]
    engine.confirm_handoff(
        report.handoff_id, actor_id="lead-alpha", stopped_session=task.session_id,
        checkpoint=report.checkpoint_commit,
    )
    assert not engine.get_active_leases_for_account("shared")
    with pytest.raises(PolicyViolation):
        engine.reassign_after_handoff(
            task.assignment_id,
            new_agent_id="second",
            new_session_id="beta-second",
            actor_id="lead-alpha",
        )
    engine.disable_member("alpha", "second", actor_id="web-admin")
    with pytest.raises(PolicyViolation, match="disabled"):
        engine.reassign_after_handoff(
            task.assignment_id,
            new_agent_id="second",
            new_session_id="alpha-second",
            actor_id="lead-alpha",
        )
    engine.enable_member("alpha", "second", actor_id="web-admin")
    successor = engine.reassign_after_handoff(
        task.assignment_id,
        new_agent_id="second",
        new_session_id="alpha-second",
        actor_id="lead-alpha",
    )
    assert successor.parent_assignment_id == task.assignment_id
    next_lease = engine.start_assignment(successor.assignment_id, actor_id="second")
    assert [e.aggregate_id for e in engine.events if e.event_type == "lease.released"] == [
        lease.lease_id
    ]
    (handoff,) = [e for e in engine.events if e.event_type == "assignment.handed_off"]
    assert handoff.payload["handoff_id"] == report.handoff_id
    view = project_views(tmp_path / "audit", engine.events, utc_now())["alpha"]
    (active,) = view["usage"]["active_usage"]
    assert active["lease_id"] == next_lease.lease_id
    assert active["account_id"] == "backup"
