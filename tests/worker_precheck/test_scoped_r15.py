import pytest

from madk_core.assignment_inbox import LEADER_ID
from madk_core.assignment_inbox.identity import CLOUD, MAC, SHARED
from madk_core.assignment_inbox.team import inspect_team
from madk_core.candidate_check import check
from madk_core.worker_precheck import precheck

STAMP = "2026-12-13T00:00:00Z"


def row(issue, identifier=1, stage="首项执行", text=""):
    target = (
        "指定 Mac @JohnBrown-31243，Refs #52。"
        if issue == 52
        else "指定 云 Codex 2 @JohnBrown-31243，Refs #53。Worker ID cloud-codex-02。"
    )
    return {
        "id": identifier,
        "updated_at": STAMP,
        "user": {"id": LEADER_ID, "login": "weiyuzzz"},
        "body": f"### Leader 派单 · MADK-{issue}-R1 · {stage} · 5 点\n{target}\n{text}",
    }


def seed(root, worker, issue, rows):
    return inspect_team(
        root,
        account=SHARED,
        worker_id=worker,
        issue=issue,
        live=True,
        reader=lambda *_: (rows, None),
    )


@pytest.mark.parametrize("worker,issue,other", [(MAC, 52, CLOUD), (CLOUD, 53, MAC)])
def test_scoped_history_and_mapping(tmp_path, worker, issue, other):
    notice = seed(
        tmp_path,
        worker,
        issue,
        [row(issue, 1, "Reserved 预留"), row(issue, 2, text="替代原预留评论 1。")],
    )
    old = precheck(tmp_path, SHARED, issue, 1, worker_id=worker)
    assert old["history_status"] == "superseded" and old["status"] == "blocked"
    new = precheck(tmp_path, SHARED, issue, 2, worker_id=worker)
    assert new["history_status"] == "replacement" and new["status"] == "manual_check"
    assert new["worker_id"] == worker and not new["execution_authorized"]
    assert precheck(tmp_path, SHARED, issue, 2, worker_id=other)["status"] == "unknown"
    assert check(notice, SHARED, 2)["status"] == "unknown"
    mapping = {
        "schema_version": "2.0",
        "worker_id": worker,
        "account": SHARED,
        "comment_id": 2,
        "updated_at": STAMP,
        "task_id": f"MADK-{issue}-R1",
        "issue_ref": f"weiyuzzz/multi-agent-development-kit#{issue}",
        "project_id": "fixture",
        "worker_agent_id": worker,
        "assignment_id": "packet",
        "revision": "a" * 40,
    }
    for changes, code in [
        ({}, "snapshot_missing"),
        ({"worker_id": other}, "wrong_worker"),
        ({"worker_agent_id": other}, "wrong_worker"),
        ({"updated_at": "2026-12-13T00:00:01Z"}, "notification_version_conflict"),
    ]:
        result = precheck(tmp_path, SHARED, issue, 2, worker_id=worker, mapping=mapping | changes)
        assert result["status"] in ("unknown", "blocked")
        assert (
            check(notice, SHARED, 2, worker_id=worker, mapping=mapping | changes)["reason_code"]
            == code
        )
    delta = seed(tmp_path, worker, issue, [])
    assert check(delta, SHARED, 2, worker_id=worker, mapping=mapping)["status"] == "blocked"


def test_no_v2_fallback(tmp_path):
    seed(tmp_path, None, 52, [row(52)])
    assert precheck(tmp_path, SHARED, 52, 1, worker_id=MAC)["status"] == "unknown"
    assert precheck(tmp_path, SHARED, 52, 1)["status"] == "manual_check"
    seed(tmp_path, MAC, 52, [row(52, stage="Reserved 预留")])
    assert precheck(tmp_path, SHARED, 52, 1, worker_id=MAC)["status"] == "blocked"
    assert precheck(tmp_path, SHARED, 52, 1)["status"] == "manual_check"
