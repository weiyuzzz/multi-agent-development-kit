import pytest

from madk_core.assignment_inbox import LEADER_ID, InboxError
from madk_core.assignment_inbox.team import inspect_team
from madk_core.inbox_watch import team

ACCOUNT = "zephyrlin72-source"
REF = "恢复原任务，替代原预留评论 10 和旧基线。"


def item(identifier, text="", stage="首项执行", version=1):
    return {
        "id": identifier,
        "updated_at": f"2026-12-13T00:00:0{version}Z",
        "user": {"id": LEADER_ID, "login": "weiyuzzz"},
        "body": f"### Leader 派单 · MADK-28-R7 · {stage} · 5 点\n指定 Windows @{ACCOUNT}，Refs #28。\n{text}",
    }


@pytest.fixture
def scan(tmp_path, monkeypatch, capsys):
    def run(rows):
        def reader(*_):
            if isinstance(rows, Exception):
                raise rows
            return rows, None

        monkeypatch.setattr(
            team, "inspect_team", lambda *a, **kw: inspect_team(*a, **kw, reader=reader)
        )
        team.watch_team(tmp_path, ACCOUNT, [28], live=True)
        return capsys.readouterr().out

    return run


def test_replacement_edit_removal_restart_and_ack(scan, tmp_path, capsys):
    old = item(10, stage="Reserved 预留")
    new = item(20, REF)
    scan([old])
    for _ in range(2):
        out = scan([old, new])
        assert "已替代预留 10" in out and "issuecomment-10" not in out
    team.acknowledge_team(tmp_path, ACCOUNT, 28, (20, new["updated_at"]))
    capsys.readouterr()
    assert "issuecomment-" not in scan([old, new])
    assert "待核对" in scan([old, item(20, "改派", version=2)])
    assert "待核对" in scan([old])


@pytest.mark.parametrize("text", ["", "> " + REF, REF + REF, "替代原预留评论 99。"])
def test_ambiguous(scan, text):
    assert "待核对" in scan([item(10, stage="Reserved 预留"), item(20, text)])


def test_cycle_wrong_worker_and_incomplete(scan):
    old = item(10, REF.replace("10", "20"), "Reserved 预留")
    assert "待核对" in scan([old, item(20, REF)])
    old = item(10, stage="Reserved 预留", version=2)
    old["body"] = old["body"].replace(ACCOUNT, "other")
    assert "待核对" in scan([old, item(20, REF)])
    assert "待核对" in scan(InboxError("incomplete_page"))


def test_interrupt_after_commit(scan, tmp_path, monkeypatch, capsys):
    def interrupt(*_):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(team, "_commit", interrupt)
        with pytest.raises(KeyboardInterrupt):
            scan([item(10, stage="Reserved 预留"), item(20, REF)])
    team.watch_team(tmp_path, ACCOUNT, [28])
    assert "已替代预留 10" in capsys.readouterr().out
