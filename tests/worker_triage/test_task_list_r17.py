import json
from pathlib import Path

import jsonschema
import pytest

from madk_core import worker_triage as triage
from madk_core.assignment_inbox import LEADER_ID, InboxError
from madk_core.assignment_inbox.identity import CLOUD, MAC, SHARED
from madk_core.assignment_inbox.team import ACCOUNTS, inspect_team
from madk_core.worker_triage.__main__ import main

WINDOWS = "zephyrlin72-source"
SCHEMA = json.loads(
    (Path(__file__).resolve().parents[2] / "schemas/worker-triage/result.schema.json").read_text()
)


def row(account, issue, identifier=1, stage="首项执行", text=""):
    platform = ACCOUNTS[account] if issue != 53 else "云 Codex 2"
    marker = "Worker ID cloud-codex-02。" if issue == 53 else ""
    return {
        "id": identifier,
        "user": {"login": "weiyuzzz", "id": LEADER_ID},
        "updated_at": "2026-12-13T00:00:00Z",
        "body": f"### Leader 派单 · MADK-{issue}-R7 · {stage} · 8 点\n指定 {platform} @{account}，Refs #{issue}。{marker}\n{text}",
    }


def feed(monkeypatch, rows):
    calls = []

    def page(*_):
        calls.append(1)
        if isinstance(rows, Exception):
            raise rows
        return rows, None

    monkeypatch.setattr(
        triage, "inspect_team", lambda *a, **kw: inspect_team(*a, reader=page, **kw)
    )
    return calls


@pytest.mark.parametrize(
    "account,issue,worker",
    [(SHARED, 52, MAC), (SHARED, 53, CLOUD), (WINDOWS, 28, None), ("weiyuzzz", 48, None)],
)
def test_scopes_and_unchanged_delta(tmp_path, monkeypatch, account, issue, worker):
    calls = feed(monkeypatch, [row(account, issue, text="private details")])
    for live in [True, True, False]:
        report = triage.triage(tmp_path, account, issue, worker_id=worker, live=live)
        jsonschema.validate(report, SCHEMA)
        assert report["source"] == ("refreshed" if live else "cache")
        assert report["items"][0]["state"] == "candidate"
        assert "private details" not in json.dumps(report)
    assert len(calls) == 2
    assert not list(tmp_path.rglob("*watch*"))


def test_history_and_partial_page(tmp_path, monkeypatch):
    rows = [row(WINDOWS, 28, 1, "Reserved 预留"), row(WINDOWS, 28, 2, text="替代原预留评论 1。")]
    calls = feed(monkeypatch, rows)
    report = triage.triage(tmp_path, WINDOWS, 28, live=True)
    assert len(calls) == 1
    assert [i["state"] for i in report["items"]] == ["superseded", "candidate"]
    feed(monkeypatch, InboxError("incomplete_page"))
    failed = triage.triage(tmp_path, WINDOWS, 28, live=True)
    assert failed["source"] == "unknown" and failed["items"] == []
    assert triage.triage(tmp_path, WINDOWS, 28)["items"] == report["items"]


def test_reservation_and_ambiguous_history(tmp_path, monkeypatch):
    feed(monkeypatch, [row(SHARED, 52, 1, "Reserved 预留")])
    assert (
        triage.triage(tmp_path, SHARED, 52, worker_id=MAC, live=True)["items"][0]["state"]
        == "reserved"
    )
    assert not triage.triage(tmp_path, SHARED, 53, worker_id=CLOUD)["items"]
    feed(monkeypatch, [row(SHARED, 52, 1, "Reserved 预留"), row(SHARED, 52, 2)])
    assert {
        i["state"] for i in triage.triage(tmp_path, SHARED, 52, worker_id=MAC, live=True)["items"]
    } == {"unknown"}


@pytest.mark.parametrize("worker,issue", [(None, 52), (MAC, 53), (CLOUD, 52)])
def test_invalid_shared_scope(tmp_path, worker, issue):
    with pytest.raises(ValueError):
        triage.triage(tmp_path, SHARED, issue, worker_id=worker, live=True)
    assert not list(tmp_path.iterdir())


def test_default_offline_cli(tmp_path, capsys):
    assert main(["--cache-dir", str(tmp_path), "--account", WINDOWS, "--issue", "28"]) == 0
    assert "可能已交付" in capsys.readouterr().out
    assert not list(tmp_path.iterdir())
