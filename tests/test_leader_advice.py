import json
import time
from copy import deepcopy
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from test_goal_lifecycle import LEADER, A, B
from test_goal_lifecycle import managed as managed_fixture

from madk_core import leader_host as host
from madk_core.errors import PolicyViolation
from madk_core.leader_advice import compare, read_evidence

managed = managed_fixture


@pytest.fixture
def evidence(managed):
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
    rows = host._workers(cfg, agents, events, args)
    packet, state = host._select(adapter, cfg, agents, events, args, rows=rows)
    return (cfg, agents, events, rev, rows, packet, state, [], data, now)


def test_zero_writes_and_replay(managed, evidence, capsys):
    adapter, args = managed
    args.action = "cycle"
    args.rounds = 1
    schema = Path("schemas/leader-advice/input-v1.json")
    Draft202012Validator(json.loads(schema.read_text())).validate(evidence[-2])
    before = {p: p.read_bytes() for p in args.planning.iterdir()}
    assert host.run(adapter, LEADER, args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result == host.cycle(adapter, LEADER, args)
    assert result["status"] == "compare" and len(result["alternatives"]) == 2
    assert not result["execution_authorized"] and not result["published"]
    assert result["excluded"]["worker-installation"] == "role"
    assert not result["independent_outcomes"]
    assert "approval" not in result and "packet" not in result
    assert host._head(adapter) == evidence[3] and adapter.client.refs == {"main": "b" * 40}
    assert before == {p: p.read_bytes() for p in args.planning.iterdir()}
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
