import sqlite3

from madk_core.assignment_inbox import LEADER_ID
from madk_core.assignment_inbox.team import PROJECT, inspect_team
from madk_core.worker_precheck import history, precheck

ACCOUNT = "zephyrlin72-source"
REF = "替代原预留评论 10。"


def item(identifier, text="", version=1):
    stage = "Reserved 预留" if identifier == 10 else "首项执行"
    return {
        "user": {"id": LEADER_ID, "login": "weiyuzzz"},
        "id": identifier,
        "updated_at": f"2026-12-13T00:00:0{version}Z",
        "body": f"### Leader 派单 · MADK-28-R7 · {stage} · 5 点\n指定 Windows @{ACCOUNT}，Refs #28。\n{text}",
    }


def seed(root, *rows):
    result = inspect_team(
        root, account=ACCOUNT, issue=28, live=True, reader=lambda *_: (list(rows), None)
    )
    assert not result["error_code"]


def verify(root, identifier, expected):
    result = precheck(root, ACCOUNT, 28, identifier)
    assert result["history_status"] == expected
    assert result["execution_authorized"] is False
    return result["status"]


def test_old_new_edit_and_withdraw(tmp_path):
    seed(tmp_path, item(10), item(20, REF))
    assert verify(tmp_path, 10, "superseded") == "blocked"
    assert verify(tmp_path, 20, "replacement") == "manual_check"
    seed(tmp_path, item(10), item(20, "重新考虑", 2))
    assert verify(tmp_path, 20, "conflict") == "unknown"
    seed(tmp_path, item(10))
    assert verify(tmp_path, 10, "conflict") == "blocked"
    assert precheck(tmp_path, "JohnBrown-31243", 28, 10)["status"] == "unknown"


def test_cycle_chain_and_missing_history(tmp_path):
    seed(tmp_path, item(10, "替代原预留评论 20。"), item(20, REF))
    verify(tmp_path, 20, "conflict")
    seed(tmp_path, item(10, version=2), item(20, REF), item(30, "替代原预留评论 20。"))
    verify(tmp_path, 30, "conflict")
    db = sqlite3.connect(tmp_path / PROJECT / ACCOUNT / "28" / "inbox.sqlite3")
    db.execute("DROP TABLE history")
    db.close()
    assert verify(tmp_path, 20, "missing") == "unknown"


def test_concurrent_edit(tmp_path, monkeypatch):
    seed(tmp_path, item(10), item(20, REF))
    original = history.decisions

    def race(*args):
        result = original(*args)
        seed(tmp_path, item(10), item(20, "编辑", 2))
        return result

    monkeypatch.setattr(history, "decisions", race)
    assert verify(tmp_path, 20, "changed") == "unknown"
