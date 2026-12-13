import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import jsonschema
import pytest

from madk_core import worker_brief as wb
from madk_core.assignment_inbox.identity import CLOUD, MAC, SHARED

WIN = "zephyrlin72-source"
SCHEMA = json.loads(
    (Path(__file__).resolve().parents[2] / "schemas/worker-brief/result.json").read_text(
        encoding="utf-8"
    )
)


def row(account=WIN, issue=28, cid=1, r=1, stage="首项执行", extra="secret", minutes=1):
    worker = "云 Codex 2" if issue == 53 else wb.ACCOUNTS[account]
    marker = "Worker ID cloud-codex-02。" if issue == 53 else ""
    stamp = (datetime.now(UTC) - timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "id": cid,
        "updated_at": stamp,
        "user": {"login": "weiyuzzz", "id": wb.LEADER_ID},
        "body": f"### Leader 派单 · MADK-{issue}-R{r} · {stage} · 8 点\n指定 {worker} @{account}，Refs #{issue}。{marker}\n{extra}",
    }


def run(root, mp, rows, account=WIN, issue=28, worker=None, cid=1):
    mp.setattr(wb, "_page", lambda *_: (rows, None))
    report = wb.brief(root, account, issue, cid, worker_id=worker, live=True)
    jsonschema.validate(report, SCHEMA)
    assert not report["execution_authorized"] and "secret" not in str(report)
    return report


@pytest.mark.parametrize(
    "account,issue,worker",
    [(SHARED, 52, MAC), (SHARED, 53, CLOUD), (WIN, 28, None), ("weiyuzzz", 48, None)],
)
def test_selected(tmp_path, monkeypatch, account, issue, worker):
    rows = [row(account, issue), row(account, issue, 2, 2)]
    for _ in range(2):
        brief = run(tmp_path, monkeypatch, rows, account, issue, worker, 2)["brief"]
        assert brief["task"] == f"MADK-{issue}-R2" and brief["url"].endswith("comment-2")


def test_offline_scope(tmp_path, monkeypatch):
    monkeypatch.setattr(wb, "_page", lambda *_: pytest.fail())
    assert "reason" in wb.brief(tmp_path, WIN, 28, 1)
    assert "reason" in wb.brief(tmp_path, SHARED, 53, 1, worker_id=MAC, live=True)
    assert not list(tmp_path.iterdir())


def test_stale_reserved_receipt(tmp_path, monkeypatch):
    assert "reason" in run(tmp_path / "stale", monkeypatch, [row(minutes=1500)])
    assert "reason" in run(tmp_path / "reserve", monkeypatch, [row(stage="Reserved 预留")])
    receipt = row(cid=2)
    receipt["body"] = "ACCEPTED · MADK-28-R1 · secret"
    assert "reason" in run(tmp_path, monkeypatch, [row(), receipt])


def test_replacement(tmp_path, monkeypatch):
    rows = [row(stage="Reserved 预留", minutes=3), row(cid=2, extra="替代原预留评论 1。")]
    assert "替代" in run(tmp_path, monkeypatch, rows)["reason"]
    assert "brief" in run(tmp_path, monkeypatch, rows, cid=2)


def test_refresh_failure_and_change(tmp_path, monkeypatch):
    rows = [row(minutes=3)]
    first = run(tmp_path, monkeypatch, rows)["brief"]

    def fail(*args):
        raise wb.InboxError("timeout")

    monkeypatch.setattr(wb, "_page", fail)
    assert "reason" in wb.brief(tmp_path, WIN, 28, 1, live=True)
    newer = [row(minutes=1)]
    second = run(tmp_path, monkeypatch, newer)["brief"]
    assert first["version"] != second["version"]
    assert "reason" in run(tmp_path, monkeypatch, rows)


def test_concurrent_change(tmp_path, monkeypatch):
    original = wb.triage
    calls = []

    def changed(*a, **kw):
        calls.append(1)
        return original(*a, **kw) if len(calls) == 1 else {}

    monkeypatch.setattr(wb, "triage", changed)
    assert "换代" in run(tmp_path, monkeypatch, [row()])["reason"]
