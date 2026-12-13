import pytest

from madk_core.assignment_inbox import LEADER_ID, InboxError
from madk_core.assignment_inbox.identity import CLOUD, MAC, SHARED
from madk_core.assignment_inbox.team import inspect_team
from madk_core.inbox_watch import WatchError, _exclusive, team

STAMP = "2026-12-13T00:00:00Z"


def item(issue):
    target = (
        "指定 Mac @JohnBrown-31243，Refs #52。"
        if issue == 52
        else "指定 云 Codex 2 @JohnBrown-31243，Refs #53。Worker ID cloud-codex-02。"
    )
    return {
        "id": 123,
        "updated_at": STAMP,
        "user": {"id": LEADER_ID, "login": "weiyuzzz"},
        "body": f"### Leader 派单 · MADK-{issue}-R5-F1 · 首项执行 · 5 点\n{target}",
    }


def read(root, worker, issue, rows=None):
    def page(*_):
        if isinstance(rows, Exception):
            raise rows
        return rows, None

    return inspect_team(
        root, account=SHARED, worker_id=worker, issue=issue, live=rows is not None, reader=page
    )


def test_scoped_replay_and_local_ack(tmp_path, capsys):
    for worker, issue in ((None, 52), (MAC, 52), (CLOUD, 53)):
        assert read(tmp_path, worker, issue, [item(issue)])["candidates"]
        assert not read(tmp_path, worker, issue, [item(issue)])["candidates"]
    team.acknowledge_team(tmp_path, SHARED, 52, (123, STAMP), worker_id=MAC)
    capsys.readouterr()
    for worker, issue in ((None, 52), (MAC, 52), (CLOUD, 53)):
        team.watch_team(tmp_path, SHARED, [issue], worker_id=worker)
        assert ("issuecomment-123" in capsys.readouterr().out) == (worker != MAC)


@pytest.mark.parametrize("worker,issue", [(None, 53), (MAC, 53), (CLOUD, 52), ("../other", 52)])
def test_invalid_scope(tmp_path, worker, issue):
    assert read(tmp_path, worker, issue, [item(issue)])["status"] == "unknown"
    assert not list(tmp_path.iterdir())


def test_ambiguous_retarget_quote_and_rate(tmp_path):
    raw = item(53)
    assert not read(tmp_path, CLOUD, 53, [dict(raw, body="> " + raw["body"])])["candidates"]
    raw["updated_at"] = "2026-12-13T00:00:01Z"
    assert read(tmp_path, CLOUD, 53, [raw])["candidates"]
    bad = dict(raw, body=raw["body"].replace("cloud-codex-02", "mac"))
    assert read(tmp_path, CLOUD, 53, [bad])["error_code"] == "identity_needs_review"
    assert read(tmp_path, CLOUD, 53, InboxError("rate_limited"))["error_code"] == "rate_limited"
    assert read(tmp_path, CLOUD, 53)["candidates"]
    moved = dict(item(52), updated_at="2026-12-13T00:00:02Z")
    assert read(tmp_path, CLOUD, 53, [moved])["candidates"][0]["change"] == "withdrawn"


def test_worker_locks(tmp_path):
    mac, _ = team._scope(tmp_path, SHARED, [52], MAC)
    cloud, _ = team._scope(tmp_path, SHARED, [53], CLOUD)
    with _exclusive(mac), _exclusive(cloud), pytest.raises(WatchError), _exclusive(mac):
        pytest.fail("second writer entered")


def test_reserved_53_history_replay(tmp_path, capsys):
    # Reduced from #53 comment 7675188948. Keep the scope and the relevant prose.
    row = item(53)
    row.update(id=7675188948, updated_at="2026-12-13T15:39:35Z")
    row["body"] = (
        "### Leader 派单 · MADK-53-R12 · Reserved 预留 · 8 点\n"
        + row["body"].splitlines()[1]
        + "\n禁止透传自由正文，预留、过期、错范围、已替代、回执冲突、离线或状态不明只给核对原因。"
    )
    read(tmp_path, CLOUD, 53, [row])
    team.watch_team(tmp_path, SHARED, [53], worker_id=CLOUD)
    out = capsys.readouterr().out
    assert "预留 · MADK-53-R12" in out and "issuecomment-7675188948" in out
    assert "待核对" not in out and "首项候选" not in out
