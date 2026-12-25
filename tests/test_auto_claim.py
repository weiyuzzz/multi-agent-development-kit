"""Authenticated foreground intake without remote writes or a task executor."""

import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

import jsonschema
import pytest
from test_dispatch_watch import Client
from test_github_adapter import (
    LEADER_CREDENTIAL,
    PROJECT_REPOSITORY,
    WORKER_B_CREDENTIAL,
    WORKER_CREDENTIAL,
    assignment_packet,
    handoff_report,
)
from test_outcome_context import install, project

from madk_core import github_cli
from madk_core.cli import main
from madk_core.github_adapter import GitHubProjectAdapter
from madk_core.worker_host import claim
from madk_core.worker_host.store import HostAlreadyRunning, HostControl, StateStore

SCHEMA = json.loads((Path(__file__).parents[1] / "docs/auto-claim-receipt.schema.json").read_text())
ARGS = ["github", "auto-claim", "--project-repository", PROJECT_REPOSITORY]
KEY = "project-a", "worker-a"


@pytest.fixture
def adapter(monkeypatch):
    client = Client()
    install(client, project())
    monkeypatch.setattr(github_cli, "GitHubClient", lambda *args, **kwargs: client)
    monkeypatch.setenv("GITHUB_TOKEN", "synthetic")
    monkeypatch.setenv("MADK_AGENT_CREDENTIAL", WORKER_CREDENTIAL)
    return GitHubProjectAdapter(client, PROJECT_REPOSITORY)


def publish(adapter, **overrides):
    adapter.publish_assignment(assignment_packet() | overrides, actor_credential=LEADER_CREDENTIAL)


@pytest.fixture
def run(adapter, tmp_path, capsys):
    def call(*args, error=False):
        client = adapter.client
        before = deepcopy((client.files, client.comments, client.put_count))
        assert main([*ARGS, "--state-dir", str(tmp_path / "host"), *args]) == (2 if error else 0)
        out, err = capsys.readouterr()
        assert before == (client.files, client.comments, client.put_count)
        for secret in (
            WORKER_CREDENTIAL,
            LEADER_CREDENTIAL,
            "synthetic",
            str(tmp_path),
            "endpoint",
        ):
            assert secret not in out + err
        if error:
            assert not out
            return
        result = json.loads(out)
        jsonschema.validate(result, SCHEMA)
        assert result["execution_authorized"] is False and result["executed"] is False
        return result

    return call


def test_default_dry_run_and_restart(adapter, run, tmp_path):
    publish(adapter)
    preview = run("--rounds", "3")
    assert preview["status"] == "would_claim" and preview["dry_run"]
    assert preview["assignment_id"] == assignment_packet()["assignment_id"]
    assert preview == run("--dry-run")
    assert not (tmp_path / "host").exists()
    receipt = run("--claim", "--rounds", "3")
    assert receipt == dict(preview, status="awaiting_confirmation", dry_run=False)
    assert receipt["human_confirmation_required"] is True
    assert run("--claim") == dict(receipt, status="already_claimed")
    with closing(StateStore(tmp_path / "host").connect()) as db:
        assert (
            db.execute("SELECT digest FROM github_claims_v1").fetchone()[0]
            == receipt["packet_sha256"]
        )
        for table in ("tasks", "mock_receipts"):
            assert not db.execute(f"SELECT * FROM {table}").fetchall()


def test_idle_then_claim_once(adapter, monkeypatch, capsys, tmp_path):
    def next_round(seconds):
        assert seconds == 60
        publish(adapter)

    monkeypatch.setattr(claim.time, "sleep", next_round)
    assert (
        main([*ARGS, "--claim", "--state-dir", str(tmp_path), "--interval", "60", "--rounds", "3"])
        == 0
    )
    lines = capsys.readouterr().out.splitlines()
    assert [json.loads(line)["status"] for line in lines] == ["idle", "awaiting_confirmation"]


def test_competing_claims(adapter, tmp_path, monkeypatch):
    publish(adapter)
    StateStore(tmp_path)
    args = SimpleNamespace(state_dir=tmp_path, claim=True, device=None)
    barrier = Barrier(2)
    original = StateStore.host_lock

    def race(store, *key):
        barrier.wait(timeout=10)
        return original(store, *key)

    monkeypatch.setattr(StateStore, "host_lock", race)

    def attempt(_):
        try:
            return claim.inspect_once(adapter, WORKER_CREDENTIAL, args)["status"]
        except HostAlreadyRunning:
            return "busy"

    with ThreadPoolExecutor(2) as pool:
        statuses = list(pool.map(attempt, range(2)))
    assert statuses.count("awaiting_confirmation") == 1
    assert "busy" in statuses or "already_claimed" in statuses


def test_host_mutex_and_local_control(adapter, tmp_path, run):
    publish(adapter)
    store = StateStore(tmp_path / "host")
    with store.host_lock(*KEY):
        run("--claim", error=True)
    control = HostControl(store, *KEY)
    control.request("pause")
    run("--claim", error=True)
    control.request("resume")
    assert run("--claim")["status"] == "awaiting_confirmation"


def test_reserved_other_worker_and_leader(adapter, run, monkeypatch, tmp_path):
    publish(adapter, assignment_type="reserved")
    assert run("--claim")["status"] == "idle"
    monkeypatch.setenv("MADK_AGENT_CREDENTIAL", WORKER_B_CREDENTIAL)
    assert run("--claim")["status"] == "idle"
    monkeypatch.setenv("MADK_AGENT_CREDENTIAL", LEADER_CREDENTIAL)
    run("--claim", error=True)
    assert not (tmp_path / "host").exists()


def test_dependency_review(adapter, run, tmp_path):
    publish(adapter, dependencies=["needs review"])
    assert run("--claim")["status"] == "manual_review"
    assert not (tmp_path / "host").exists()


def test_pause_and_handoff(adapter, run, tmp_path):
    publish(adapter)
    config = project()
    config["policies"]["dispatch"]["paused"] = True
    install(adapter.client, config)
    assert run("--claim")["status"] == "paused"
    install(adapter.client, project())
    adapter.register_session("session-worker-a", actor_credential=WORKER_CREDENTIAL)
    adapter.publish_handoff(handoff_report(), actor_credential=WORKER_CREDENTIAL)
    assert run("--claim")["status"] == "idle"
    assert not (tmp_path / "host").exists()


@pytest.mark.parametrize("fault", ["missing", "duplicate", "closed", "drift", "two", "changed"])
def test_uncertain_evidence(adapter, run, monkeypatch, fault):
    publish(adapter)
    if fault == "missing":
        adapter.client.comments.clear()
    elif fault == "duplicate":
        adapter.client.comments.append(dict(adapter.client.comments[0], id=999))
    elif fault == "closed":
        adapter.client.issue["state"] = "closed"
    elif fault == "drift":
        heads = iter(["a" * 40, "b" * 40])
        monkeypatch.setattr(claim, "_head", lambda _: next(heads))
    elif fault == "two":
        events = adapter.read_events()
        events.append(dict(events[0], event_id="two", aggregate_id="asg_other"))
        monkeypatch.setattr(GitHubProjectAdapter, "read_events", lambda _: events)
    else:
        install(adapter.client, project(state="blocked"))
    run("--claim", error=True)


@pytest.mark.parametrize(
    "args",
    [
        ["--rounds", "0"],
        ["--interval", "59"],
        ["--project-branch", "other"],
        ["--api-url", "https://example.invalid"],
    ],
)
def test_invalid_options(run, args):
    run(*args, error=True)


def test_explicit_opt_in(adapter):
    assert main([*ARGS, "--claim"]) == 2
    with pytest.raises(SystemExit):
        main([*ARGS, "--cla"])
    with pytest.raises(SystemExit):
        main([*ARGS, "--dry-run", "--claim"])


def test_changed_history_after_claim(adapter, run, monkeypatch):
    publish(adapter)
    assert run("--claim")["status"] == "awaiting_confirmation"
    events = adapter.read_events()
    events[0]["event_id"] = "rewritten"
    monkeypatch.setattr(GitHubProjectAdapter, "read_events", lambda _: events)
    run("--claim", error=True)


def test_delivery_requires_matching_release():
    from madk_core.errors import PolicyViolation

    report = {"assignment_id": "prior", "from_session_id": "s1", "checkpoint_commit": "a" * 40}
    delivery = {
        "aggregate_type": "assignment",
        "aggregate_id": "prior",
        "event_type": "assignment.delivered",
        "payload": report,
    }
    release = {
        "aggregate_type": "execution_lease",
        "aggregate_id": "delivery-prior",
        "event_type": "lease.released",
        "actor_id": "leader-a",
        "payload": dict(report, reason="pr_created", stopped_session="s1"),
    }
    assert not claim._closed([delivery], "leader-a")
    assert claim._closed([delivery, release], "leader-a") == {"prior"}
    release["payload"]["stopped_session"] = "s2"
    with pytest.raises(PolicyViolation):
        claim._closed([delivery, release], "leader-a")


def test_restart_cannot_replace_unresolved_claim(tmp_path):
    from madk_core.errors import PolicyViolation

    store = StateStore(tmp_path)
    first = assignment_packet()
    other = dict(first, assignment_id="asg_next")
    events = [
        {
            "aggregate_type": "assignment",
            "event_type": "assignment.created",
            "aggregate_id": first["assignment_id"],
            "payload": {},
        }
    ]
    assert claim._record(store, KEY, first, events) == "awaiting_confirmation"
    with pytest.raises(PolicyViolation):
        claim._record(store, KEY, other, events)
    with pytest.raises(PolicyViolation):
        claim._record(store, KEY, dict(first, branch="other"), events)
    events.append(dict(events[0], event_type="assignment.cancelled", actor_id="leader-a"))
    assert claim._record(store, KEY, other, events) == "awaiting_confirmation"


@pytest.mark.parametrize("gap", ["revision", "packet", "comment"])
def test_publication_race_rechecks_before_claim(adapter, monkeypatch, tmp_path, capsys, gap):
    publish(adapter)
    client = adapter.client
    if gap == "revision":
        heads = iter(["a" * 40, "b" * 40, "b" * 40, "b" * 40])
        monkeypatch.setattr(claim, "_head", lambda _: next(heads))
    elif gap == "packet":
        key = PROJECT_REPOSITORY, ".madk/assignments/" + assignment_packet()["assignment_id"] + ".json"
        packet = client.files.pop(key)
    else:
        comment = client.comments.pop()

    def complete(seconds):
        assert seconds == 60
        assert not list(tmp_path.rglob("*.sqlite*")) or gap == "revision"
        if gap == "packet":
            client.files[key] = packet
        elif gap == "comment":
            client.comments.append(comment)

    monkeypatch.setattr(claim.time, "sleep", complete)
    args = [*ARGS, "--claim", "--state-dir", str(tmp_path), "--interval", "60", "--rounds", "2"]
    assert main(args) == 0
    out, err = capsys.readouterr()
    assert "retry" in err
    assert json.loads(out)["status"] == "awaiting_confirmation"


def test_persistent_gap_stops_without_claim(adapter, monkeypatch, tmp_path, capsys):
    publish(adapter)
    adapter.client.comments.clear()
    waits = []
    monkeypatch.setattr(claim.time, "sleep", waits.append)
    assert main([*ARGS, "--claim", "--state-dir", str(tmp_path), "--rounds", "30"]) == 2
    out, err = capsys.readouterr()
    assert not out and "comment" in err and waits == [120, 120]
    assert not list(tmp_path.iterdir())


def test_duplicate_comment_does_not_retry(adapter, monkeypatch, run):
    publish(adapter)
    adapter.client.comments.append(dict(adapter.client.comments[0], id=999))
    waits = []
    monkeypatch.setattr(claim.time, "sleep", waits.append)
    run("--claim", "--rounds", "3", error=True)
    assert waits == []
