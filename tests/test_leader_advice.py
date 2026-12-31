import json
import time
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from jsonschema import Draft202012Validator
from test_goal_lifecycle import LEADER, SHA, A, B, install
from test_goal_lifecycle import managed as managed_fixture
from test_leader_transfer import stopped as stopped_fixture

from madk_core import leader_host as host
from madk_core.errors import PolicyViolation
from madk_core.leader_advice import compare, read_evidence
from madk_core.leader_status import _attach_quota_snapshot
from madk_core.overview.heartbeat import observation, report_path
from madk_core.quota_sync import write_quota_summaries

managed = managed_fixture
stopped = stopped_fixture


def stamp(t):
    return datetime.fromtimestamp(t, UTC).isoformat()


@pytest.fixture
def evidence(managed, monkeypatch):
    adapter, args = managed
    args.apply = False
    args.compare_advice = args.planning / "evidence.json"
    cfg, agents, events, rev = host._snapshot(adapter, LEADER, args)
    now = int(time.time())
    data = {
        "version": 1,
        "project": cfg["project_id"],
        "revision": rev,
        "issue": A,
        "observed": now - 5,
        "expires": now + 250,
        "kind": "feature",
        "pools": {
            a["account_id"]: {"scope": "free", "windows": {"10080": 80}} for a in agents["agents"]
        },
        "models": {w: {"model": None} for w in ("worker-a", "worker-b")},
        "samples": [],
    }
    args.compare_advice.write_text(json.dumps(data))
    # Use the real file readers instead of the lifecycle fixture's timeless hints.
    args.quota_snapshot = args.planning / "quota"
    args.heartbeat_dir = args.planning / "beats"
    args.heartbeat_dir.mkdir()
    monkeypatch.setattr(host, "observation", observation)
    monkeypatch.setattr(host, "_attach_quota_snapshot", _attach_quota_snapshot)
    write_quota_summaries(
        args.quota_snapshot,
        [
            {
                "schema_version": "1.0",
                "account_id": account,
                "state": "known",
                "remaining_percent": 85,
                "observed_at": stamp(now - 5),
                "reset_at": stamp(now + 180),
                "confidence": "reported",
                "hint": "none",
                "generated_at": stamp(now - 3),
                "observation_count": 1,
            }
            for account in data["pools"]
        ],
    )
    for agent in agents["agents"]:
        name = agent["agent_id"]
        report_path(args.heartbeat_dir, data["project"], name).write_text(
            json.dumps(
                {
                    "version": 1,
                    "project": data["project"],
                    "worker": name,
                    "heartbeat_at": now - 2,
                    "observed_at": now - 1,
                    "stale_after_seconds": 120,
                    "online_status": "online",
                }
            )
        )
    rows = host._workers(cfg, agents, events, args)
    packet, state = host._match(cfg, agents, events, rows, host._latest(events), [])
    return (cfg, agents, events, rev, rows, packet, state, [], data, now)


def test_zero_writes_and_replay(managed, evidence, capsys):
    adapter, args = managed
    args.action = "cycle"
    args.rounds = 1
    schema = Path("schemas/leader-advice/input-v1.json")
    Draft202012Validator(json.loads(schema.read_text())).validate(evidence[-2])

    def files():
        return {p: p.read_bytes() for p in args.planning.rglob("*") if p.is_file()}

    before = files()
    assert host.run(adapter, LEADER, args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result == host.cycle(adapter, LEADER, args)
    assert result["status"] == "compare" and len(result["alternatives"]) == 2
    assert not result["execution_authorized"] and not result["published"]
    assert result["excluded"]["worker-installation"] == "role"
    assert not result["independent_outcomes"]
    assert "approval" not in result and "packet" not in result
    assert host._head(adapter) == evidence[3] and adapter.client.refs == {"main": "b" * 40}
    assert before == files()
    assert not args.state_dir.exists()
    assert "codex-worker-account" not in json.dumps(result)
    args.apply = True
    with pytest.raises(PolicyViolation, match="read-only"):
        host.cycle(adapter, LEADER, args)


@pytest.mark.parametrize(
    ("scope", "windows", "reason"),
    [
        ("busy", {"300": 92}, "account_busy"),
        ("paused", {"10080": 92}, "account_paused"),
        ("unknown", {}, "account_unknown"),
        ("free", {"300": None, "10080": 92}, "window_unverified"),
        ("free", {"300": 97, "10080": 15}, "window_low"),
    ],
)
def test_unavailable(evidence, scope, windows, reason):
    for pool in evidence[-2]["pools"].values():
        pool.update(scope=scope, windows=windows)
    result = compare(*evidence)
    assert result["status"] == "wait"
    assert result["excluded"]["worker-a"] == reason


def test_alias_and_unreleased_delivery(evidence):
    agents = evidence[1]["agents"]
    agents[2]["account_id"] = agents[1]["account_id"]
    result = compare(*evidence)
    assert len(result["alternatives"]) == 1
    assert "same_account" in result["excluded"].values()
    row = next(w for w in evidence[4] if w["worker"] == "worker-a")
    row["counts"]["delivered"] = 1
    row["heartbeat"]["availability"] = "offline"
    assert compare(*evidence)["excluded"]["worker-b"] == "occupied"
    row["counts"].clear()
    assert compare(*evidence)["excluded"]["worker-a"] == "heartbeat_unverified"


def test_expired_paused_and_drift(evidence):
    mutated = list(evidence)
    mutated[-1] = evidence[-2]["expires"]
    assert compare(*mutated)["reason"] == "refresh_evidence"
    mutated[6] = {"status": "paused_or_reviewing"}
    assert compare(*mutated)["reason"] == "paused_or_reviewing"
    evidence[-2]["revision"] = "f" * 40
    assert compare(*evidence)["reason"] == "refresh_binding"


def test_history_and_independent_outcomes(evidence):
    data = evidence[-2]
    data["models"]["worker-a"] = {"model": 60, "other": None, "unmeasured": 50, "extra": 45}
    data["samples"] = [
        {
            "id": str(i),
            "kind": "feature",
            "model": "model",
            "accepted": i != 9,
            "first_pass": True,
            "execution": 20,
            "waiting": i,
            "rework": 0,
            "review": 7,
            "handoff": 1,
        }
        for i in range(10)
    ]
    data["samples"].append(dict(data["samples"][0], id="different", kind="docs"))
    result = compare(*evidence)
    assert len(result["alternatives"]) == 3
    assert any(
        a["history"] == {"status": "insufficient", "count": 9} for a in result["alternatives"]
    )
    data["samples"][9]["accepted"] = True
    evidence[0]["policies"]["outcome_control"]["tasks"][B]["depends"] = []
    result = compare(*evidence)
    assert [i["issue"] for i in result["independent_outcomes"]] == [A, B]
    sample = result["alternatives"][0]
    assert sample["history"]["seconds"]["waiting"] == {"p50": 4.5, "p90": 8}
    assert sample["handoff_seconds"] == 60


def test_duplicate_keys_and_malformed_inputs(managed, evidence):
    path = managed[1].compare_advice
    invalid = deepcopy(evidence[-2])
    invalid["models"]["worker-a"]["model"] = False
    for text in ('{"a":1,"a":2}', json.dumps(invalid), "[]"):
        path.write_text(text)
        with pytest.raises(PolicyViolation):
            read_evidence(path)


def test_no_capacity_and_changed_head(managed, evidence, monkeypatch):
    adapter, args = managed
    monkeypatch.setattr(host, "observation", lambda *args: None)
    result = host.cycle(adapter, LEADER, args)
    assert result["status"] == "wait"
    assert result["excluded"]["worker-a"] == "heartbeat_unverified"
    revisions = iter([evidence[3], evidence[3], "a" * 40])
    monkeypatch.setattr(host, "_head", lambda _: next(revisions))
    with pytest.raises(PolicyViolation, match="moved"):
        host.cycle(adapter, LEADER, args)


@pytest.mark.parametrize(
    "mode",
    [
        "paused",
        "one_slot",
        "alias",
        "same_worker",
        "low",
        "offline",
        "busy",
        "no_model",
        "overlap",
        "delivered",
        "missing_window",
        "unmanaged",
    ],
)
def test_no_parallel_capacity(evidence, mode):
    config, registry, _, _, rows, packet, _, _, data, _ = evidence
    policies = config["policies"]
    control = policies["outcome_control"]
    control["tasks"][B]["depends"] = []
    accounts = {a["agent_id"]: a for a in registry["agents"]}
    other = next(row for row in rows if row["worker"] == "worker-b")
    pool = data["pools"][accounts["worker-b"]["account_id"]]
    if mode == "one_slot":
        control["concurrency"] = 1
    elif mode == "alias":
        accounts["worker-b"]["account_id"] = accounts["worker-a"]["account_id"]
    elif mode == "same_worker":
        control["tasks"][A]["workers"] = ["worker-a"]
        packet["preferred_worker_agent_id"] = "worker-a"
    elif mode == "paused":
        for item in data["pools"].values():
            item["scope"] = "paused"
    elif mode == "low":
        pool["windows"] = {"10080": 15}
    elif mode == "offline":
        other["heartbeat"]["availability"] = "offline"
    elif mode == "busy":
        pool["scope"] = "busy"
    elif mode == "no_model":
        data["models"]["worker-b"] = {}
    elif mode == "overlap":
        for task in control["tasks"].values():
            task["resources"] = ["shared"]
    elif mode == "delivered":
        other["counts"]["delivered"] = 1
    elif mode == "missing_window":
        pool["windows"]["300"] = None
    elif mode == "unmanaged":
        del policies["lifecycle"]["tasks"][B]
    result = compare(*evidence)
    if mode == "paused":
        assert result["status"] == "wait" and not result["alternatives"]
    assert not result["independent_outcomes"]


def test_parallel_uses_distinct_eligible_workers_without_changing_inputs(evidence):
    config, _, _, _, _, _, _, _, data, _ = evidence
    config["policies"]["outcome_control"]["tasks"][B]["depends"] = []
    data["models"]["worker-a"] = {name: None for name in ("m1", "m2", "m3")}
    before = deepcopy(evidence)
    result = compare(*evidence)
    pair = result["independent_outcomes"]
    assert [(o["issue"], o["worker"]) for o in pair] == [(A, "worker-b"), (B, "worker-a")]
    assert pair[1]["criteria"] == ["AC-1"] and pair[1]["depends"] == []
    assert pair[1]["loss"] and pair[1]["model_review_required"]
    assert len(result["alternatives"]) == 3
    assert result["alternatives"][0]["plan_choice"]
    assert pair[0]["worker"] in {r["worker"] for r in result["alternatives"]}
    assert not result["published"] and not result["execution_authorized"]
    assert not result["excluded"].get(pair[0]["worker"])
    assert compare(*evidence) == result and before == evidence


def test_expiry_follows_live_capacity_and_removes_stale_choices(evidence):
    rows, now = evidence[4], evidence[-1]
    assert compare(*evidence)["expires"] == now + 118
    other = next(row for row in rows if row["worker"] == "worker-b")
    other["quota"]["reset_at"] = stamp(now + 5)
    assert compare(*evidence)["expires"] == now + 5
    later = compare(*evidence[:-1], now + 5)
    assert later["excluded"]["worker-b"] == "quota_expired"
    assert later["expires"] == now + 118
    assert {r["worker"] for r in later["alternatives"]} == {"worker-a"}
    stale = compare(*evidence[:-1], now + 119)
    assert stale["status"] == "wait" and not stale["independent_outcomes"]
    assert stale["excluded"]["worker-a"] == "heartbeat_unverified"


def test_advice_expires_while_computing(managed, evidence, monkeypatch):
    adapter, args = managed
    now = evidence[-1]
    clock = iter([now, now + 118])
    monkeypatch.setattr(host, "time", SimpleNamespace(time=lambda: next(clock)))
    result = host.cycle(adapter, LEADER, args)
    assert result["status"] == "wait" and result["reason"] == "refresh_evidence"
    assert not result["alternatives"] and not result["independent_outcomes"]


def test_unverifiable_time_or_missing_heartbeat_never_enables_advice(evidence):
    for row in evidence[4]:
        if row["worker"] == "worker-a":
            row["quota"]["reset_at"] = "2031-05-06"
        else:
            row.pop("heartbeat")
    result = compare(*evidence)
    assert result["status"] == "wait"
    assert result["excluded"]["worker-a"] == "quota_unverified"
    assert result["excluded"]["worker-b"] == "heartbeat_unverified"


def test_released_transfer_does_not_become_an_independent_outcome(stopped, evidence):
    adapter, args, report = stopped
    cfg = adapter.load_project_config()
    cfg["policies"]["outcome_control"]["tasks"][B]["depends"] = []
    install(adapter.client, cfg)
    assert host.cycle(adapter, LEADER, args)["reason"] == "awaiting_stop_confirmation"
    adapter.release_handoff(
        args.handoff_id,
        stopped_session=report["from_session_id"],
        checkpoint=SHA,
        actor_credential=LEADER,
    )
    before = host._head(adapter)
    args.compare_advice.write_text(json.dumps(dict(evidence[-2], issue=B, revision=before)))
    result = host.cycle(adapter, LEADER, args)
    assert result["status"] == "compare" and result["issue"] == B
    assert not result["independent_outcomes"]
    assert host._head(adapter) == before


def test_parallel_alias_must_also_be_a_visible_alternative(evidence):
    config, registry, _, _, rows, packet, _, _, data, _ = evidence
    tasks = config["policies"]["outcome_control"]["tasks"]
    tasks[B]["depends"] = []
    tasks[B]["workers"] = ["worker-installation"]
    data["models"]["worker-installation"] = {"model": None}
    registry["agents"][2]["account_id"] = registry["agents"][1]["account_id"]
    packet["preferred_worker_agent_id"] = "worker-b"
    short = next(r for r in rows if r["worker"] == "worker-installation")
    short["quota"]["reset_at"] = stamp(evidence[-1] + 10)
    result = compare(*evidence)
    pair = result["independent_outcomes"]
    assert pair[0]["worker"] in {o["worker"] for o in result["alternatives"]}
    assert pair[1]["worker"] == "worker-installation"
    assert result["expires"] == evidence[-1] + 10


@pytest.mark.parametrize("change", ["pause", "quota", "offline", "plan", "model", "one_worker"])
def test_advice_uses_local_inputs_after_remote_reads(managed, evidence, monkeypatch, change):
    adapter, args = managed
    head = host._head
    original = evidence[5]["preferred_worker_agent_id"]
    reads = 0

    def read_head(client):
        nonlocal reads
        reads += 1
        revision = head(client)
        if reads == 3:  # Last remote check, after the pinned snapshot.
            if change in ("pause", "model"):
                data = read_evidence(args.compare_advice)
                if change == "model":
                    data["models"].clear()
                else:
                    for pool in data["pools"].values():
                        pool["scope"] = "paused"
                args.compare_advice.write_text(json.dumps(data))
            elif change == "quota":
                for path in args.quota_snapshot.glob("*.json"):
                    row = json.loads(path.read_text())
                    row.update(
                        remaining_percent=5, observed_at=stamp(evidence[-1] - 4), hint="pause"
                    )
                    write_quota_summaries(args.quota_snapshot, [row])
            elif change in ("offline", "one_worker"):
                for agent in evidence[1]["agents"]:
                    if change == "one_worker" and agent["agent_id"] != original:
                        continue
                    path = report_path(
                        args.heartbeat_dir, evidence[0]["project_id"], agent["agent_id"]
                    )
                    path.unlink()
            else:
                path = args.planning / "REQUIREMENTS.md"
                path.write_text(path.read_text().replace("- [ ] **AC-0**", "- [x] **AC-0**"))
        return revision

    monkeypatch.setattr(host, "_head", read_head)
    result = host.cycle(adapter, LEADER, args)
    assert reads == 3
    assert not result["published"] and not result["execution_authorized"]
    assert head(adapter) == evidence[3] and not args.state_dir.exists()
    if change == "one_worker":
        assert result["status"] == "compare"
        assert len(result["alternatives"]) == 1
        choice = result["alternatives"][0]
        assert choice["plan_choice"] and choice["worker"] != original
        assert not result["independent_outcomes"]
        return
    assert result["status"] == "wait"
    assert not result["alternatives"] and not result["independent_outcomes"]
    if change == "plan":
        assert result["reason"] == "reconcile_gsd"
    else:
        expected = {
            "model": "model_unverified",
            "pause": "account_paused",
            "quota": "low_quota",
            "offline": "heartbeat_unverified",
        }
        assert result["excluded"]["worker-a"] == expected[change]


def test_advice_clock_rollback_invalidates_result(managed, evidence, monkeypatch):
    adapter, args = managed
    clock = iter([evidence[-1], evidence[-1] - 60])
    monkeypatch.setattr(host, "time", SimpleNamespace(time=lambda: next(clock)))
    result = host.cycle(adapter, LEADER, args)
    assert result["status"] == "wait" and result["reason"] == "refresh_evidence"
    assert not result["alternatives"] and not result["independent_outcomes"]
