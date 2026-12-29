"""Use real local Git, an offline project and the existing deterministic Goal transport."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_github_adapter import WORKER_B_CREDENTIAL
from test_goal_lifecycle import LEADER, PROJECT, REPO, A, goal_project, server, validate  # noqa: F401
from test_supervised import pilot  # noqa: F401
from test_worker import HANDOFF, commit, fixture, sha, start  # noqa: F401

from madk_core import auto_worker, automation, worker
from madk_core.cli import main
from madk_core.errors import PolicyViolation
from madk_core.leader_transfer import _replacement, verify_takeover
from madk_core.lifecycle import digest
from madk_core.worker_host import claim, supervised


def project():
    cfg = goal_project()
    cfg["policies"]["lifecycle"]["mode"] = "auto_delivery"
    cfg["policies"]["dispatch"]["outcomes"][A]["split"] = {
        "reason": "handoff",
        "impact": "new device",
    }
    for task in cfg["policies"]["outcome_control"]["tasks"].values():
        for criterion in task["criteria"]:
            criterion["proof"] = "product"
    return cfg


@pytest.mark.parametrize("fixture", [project()], indirect=True)
def test_authorized_takeover_replays_tested_commit(
    pilot,  # noqa: F811
    fixture,  # noqa: F811
    server,  # noqa: F811
    tmp_path,
    capsys,
    monkeypatch,
):
    api, approvals, _ = pilot
    assert main(start("a")) == 0
    first = json.loads(capsys.readouterr().out)
    root = Path(first["workspace"])
    base = sha(root)
    rows = first["acceptance_checklist"]
    rows[0]["passes"] = True
    Path(first["checklist_path"]).write_text(json.dumps(rows))
    checkpoint = commit(root, "src/api.py")
    assert main(HANDOFF[:-2] + ["python -m pytest -q", "passed", "--publish", checkpoint]) == 0
    event = fixture.read_events()[-1]
    hid = event["payload"]["handoff_id"]
    report = fixture.get_handoff_report(hid)
    cfg, agents = fixture.load_project_config(), fixture.load_agents_registry()
    packet = _replacement(cfg, event, "worker-b")
    key = packet["assignment_id"]
    permit = {
        "assignment_id": key,
        "handoff_id": hid,
        "worker": "worker-b",
        "base_sha": base,
        "checkpoint": checkpoint,
        "report_sha256": digest(report),
    }
    fixture.release_handoff(
        hid,
        stopped_session=report["from_session_id"],
        checkpoint=checkpoint,
        actor_credential=LEADER,
    )
    fixture.publish_assignment(packet, actor_credential=LEADER)
    events = fixture.read_events()
    identity = fixture.check_identity(WORKER_B_CREDENTIAL, "worker-b")
    assert claim._candidate(fixture, identity)[0] == "manual_review"
    assert claim._candidate(fixture, identity, permit)[0] == "would_claim"
    for field in ("worker", "assignment_id", "handoff_id", "checkpoint", "report_sha256"):
        with pytest.raises(PolicyViolation):
            claim._candidate(fixture, identity, {**permit, field: "changed"})
    without_release = [e for e in events if e["event_type"] != "lease.released"]
    with pytest.raises(PolicyViolation):
        verify_takeover(cfg, without_release, packet, permit)
    release = next(e for e in events if e["event_type"] == "lease.released")
    with pytest.raises(PolicyViolation):
        verify_takeover(cfg, [*without_release, release], packet, permit)
    spec = {
        "version": 1,
        "project": PROJECT,
        "business": REPO,
        "leader": "leader-a",
        "baseline": "b1",
        "homes": {"leader-a": "leader", "worker-b": "worker"},
        "takeovers": {key: permit},
        "review_sha256": "c" * 64,
        "contract": automation.contract(cfg, agents),
    }
    validate("automation", spec)
    args = SimpleNamespace(
        device="worker-b",
        assignment_id=key,
        state_dir=tmp_path / "worker-b",
        project_repository=PROJECT,
        codex_goal=True,
        timeout=90,
        spec=spec,
        authorize=lambda c, a: automation.authorize(spec, c, a),
    )
    server.reply = json.dumps(
        {"files": [{"path": "tests/test_api.py", "content": "def test_ok(): assert True\n"}]}
    )
    session, folder = supervised.location(PROJECT, (cfg["project_id"], args.device), key)
    assert session != report["from_session_id"]
    get_issue = fixture.get_issue
    monkeypatch.setattr(fixture, "get_issue", lambda *a, **kw: dict(get_issue(*a, **kw), labels=[]))
    real = worker._deliver

    real_goal = supervised._goal_digest
    seen = []

    def verify_new_checklist(folder):
        if not seen:
            assert not any(r["passes"] for r in supervised._read(folder / "acceptance.json"))
            seen.append(True)
        return real_goal(folder)

    monkeypatch.setattr(supervised, "_goal_digest", verify_new_checklist)

    def interrupt(options, folder):
        if options.publish is not None:
            raise OSError("interrupted before push")
        return real(options, folder)

    monkeypatch.setattr(worker, "_deliver", interrupt)
    with pytest.raises(OSError, match="interrupted before push"):
        auto_worker.run(fixture, WORKER_B_CREDENTIAL, args, cfg, agents)
    assert "handoff" in server.objective and "remaining" in server.objective
    assert seen and not api.pulls and not approvals
    assert supervised._read(folder / "context.json")["checkpoint"] == checkpoint
    assert supervised._read(folder / "report.json") == report
    assert (folder / "work/src/api.py").read_text() == "pass\n"
    with pytest.raises(PolicyViolation, match="outside approved scope"):
        supervised.verify_checkout(
            folder, dict(packet, scope=["tests/test_api.py"]), checkpoint, permit
        )
    with pytest.raises(PolicyViolation, match="checkout changed"):
        supervised.verify_checkout(folder, packet, base, permit)
    before = list(server.calls)
    permit["base_sha"] = checkpoint
    with pytest.raises(PolicyViolation):
        auto_worker.run(fixture, WORKER_B_CREDENTIAL, args, cfg, agents)
    assert not api.pulls and server.calls == before
    permit["base_sha"] = base
    monkeypatch.setattr(worker, "_deliver", real)
    auto_worker.run(fixture, WORKER_B_CREDENTIAL, args, cfg, agents)
    assert len(api.pulls) == 1 and server.calls == before and not approvals
    assert sum(e["event_type"] == "assignment.delivered" for e in fixture.read_events()) == 1
