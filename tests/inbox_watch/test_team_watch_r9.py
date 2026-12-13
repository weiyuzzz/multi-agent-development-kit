import pytest

from madk_core.assignment_inbox import LEADER_ID, InboxError, inspect
from madk_core.assignment_inbox.team import ACCOUNTS, inspect_team
from madk_core.inbox_watch import team
from madk_core.inbox_watch.__main__ import main

MAC, WINDOWS, CLOUD = ACCOUNTS
OLD = "2026-12-13T00:00:00Z"
NEW = "2026-12-13T00:00:01Z"


def comment(account=MAC, issue=52, *, updated=OLD, reserved=False):
    stage = "Reserved 预留" if reserved else "首项执行"
    return {
        "id": 123,
        "updated_at": updated,
        "user": {"id": LEADER_ID, "login": "weiyuzzz"},
        "body": (
            f"### Leader 派单 · MADK-{issue}-R9 · {stage} · 8 点\n"
            f"指定 {ACCOUNTS[account]} @{account}，Refs #{issue}。"
        ),
    }


def serve(monkeypatch, snapshots):
    def handle(directory, *, account, issue, live=False):
        def page(*_):
            rows = snapshots[(account, issue)]
            if isinstance(rows, BaseException):
                raise rows
            return rows, None

        return inspect_team(directory, account=account, issue=issue, live=live, reader=page)

    monkeypatch.setattr(team, "inspect_team", handle)


def invoke(directory, *args, account=MAC, issues=(52,)):
    scopes = [flag for issue in issues for flag in ("--issue", str(issue))]
    return main(["--cache-dir", str(directory), "--account", account, *scopes, *args])


@pytest.mark.parametrize("account,issue", [(MAC, 52), (WINDOWS, 26), (CLOUD, 48)])
def test_account_watch_and_ack_isolate_versions(tmp_path, monkeypatch, capsys, account, issue):
    other = next(name for name in ACCOUNTS if name != account)
    serve(
        monkeypatch,
        {
            (account, issue): [comment(account, issue)],
            (other, issue): [comment(other, issue, reserved=True)],
        },
    )
    assert invoke(tmp_path, "--live", account=account, issues=(issue,)) == 0
    assert f"issues/{issue}#issuecomment-123" in capsys.readouterr().out
    assert invoke(tmp_path, "--live", account=other, issues=(issue,)) == 0
    assert "新增 · 预留" in capsys.readouterr().out
    assert invoke(tmp_path, "--ack", "123", OLD, account=account, issues=(issue,)) == 0
    capsys.readouterr()
    assert invoke(tmp_path, account=account, issues=(issue,)) == 0
    assert "#issuecomment-123" not in capsys.readouterr().out
    assert invoke(tmp_path, account=other, issues=(issue,)) == 0
    assert "缓存（历史观察） · 新增 · 预留" in capsys.readouterr().out


def test_issue_set_rate_limit_stops_later_issues_and_rounds(tmp_path, monkeypatch, capsys):
    serve(monkeypatch, {(MAC, 52): [comment()], (MAC, 26): InboxError("rate_limited")})
    monkeypatch.setattr(team.time, "sleep", lambda *_: pytest.fail("unexpected next round"))
    assert invoke(tmp_path, "--live", "--rounds", "3", issues=(52, 26, 28)) == 1
    output = capsys.readouterr().out
    assert "Issue #26 状态未知" in output and "限流" in output and "Issue #28" not in output
    assert "新增" in output and "撤回" not in output


def test_duplicate_edit_failure_and_confirmed_withdrawal(tmp_path, monkeypatch, capsys):
    snapshots = {(MAC, 52): [comment()]}
    serve(monkeypatch, snapshots)
    delays = []
    monkeypatch.setattr(team.time, "sleep", delays.append)
    assert invoke(tmp_path, "--live", "--rounds", "2") == 0
    assert delays == [120]
    assert capsys.readouterr().out.count("本轮发现 · 新增") == 1
    snapshots[MAC, 52] = [comment(updated=NEW, reserved=True)]
    assert invoke(tmp_path, "--live") == 0
    assert "本轮发现 · 编辑 · 预留" in capsys.readouterr().out
    snapshots[MAC, 52] = InboxError("incomplete_page")
    assert invoke(tmp_path, "--live") == 1
    output = capsys.readouterr().out
    assert "状态未知" in output and "撤回" not in output
    snapshots[MAC, 52] = []
    assert invoke(tmp_path, "--live") == 0
    assert "本轮发现 · 撤回或不再可见" in capsys.readouterr().out


def test_crash_after_team_cursor_commit_preserves_history_and_recovers_removal(
    tmp_path,
    monkeypatch,
    capsys,
):
    snapshots = {(MAC, 52): [comment()]}
    serve(monkeypatch, snapshots)
    assert invoke(tmp_path, "--live") == 0
    original_commit = team._commit

    def interrupted(*_):
        raise KeyboardInterrupt

    monkeypatch.setattr(team, "_commit", interrupted)
    snapshots[MAC, 52] = []
    assert invoke(tmp_path, "--live") == 130
    capsys.readouterr()
    assert invoke(tmp_path) == 0
    assert "缓存（历史观察） · 新增" in capsys.readouterr().out
    monkeypatch.setattr(team, "_commit", original_commit)
    assert invoke(tmp_path, "--live") == 0
    assert "本轮发现 · 撤回或不再可见" in capsys.readouterr().out


def test_account_lock_blocks_overlapping_issue_sets(tmp_path, monkeypatch, capsys):
    serve(monkeypatch, {(MAC, 52): [comment()], (CLOUD, 48): [comment(CLOUD, 48)]})
    original = team.inspect_team

    def guarded(directory, *, account, issue, live=False):
        if live and account == MAC:
            assert invoke(directory, "--live", issues=(26,)) == 1
            assert invoke(directory, "--ack", "123", OLD) == 1
            assert invoke(directory, "--live", account=CLOUD, issues=(48,)) == 0
        return original(directory, account=account, issue=issue, live=live)

    monkeypatch.setattr(team, "inspect_team", guarded)
    assert invoke(tmp_path, "--live") == 0
    assert capsys.readouterr().err.count("正在运行") == 2


def test_old_cache_and_cli_kept_with_separate_team_receipt(tmp_path, monkeypatch, capsys):
    inspect(tmp_path, live=True, reader=lambda *_: ([comment()], None))
    serve(monkeypatch, {(MAC, 52): [comment()]})
    assert main(["--cache-dir", str(tmp_path), "--ack", "123", OLD]) == 0
    assert invoke(tmp_path, "--live") == 0
    assert "本轮发现 · 新增" in capsys.readouterr().out
    assert main(["--cache-dir", str(tmp_path)]) == 0
    assert "#issuecomment" not in capsys.readouterr().out


@pytest.mark.parametrize(
    "flags",
    [
        ("--account", "unknown", "--issue", "52"),
        ("--account", MAC, "--issue", "53"),
        ("--issue", "52"),
        ("--account", MAC),
        ("--account", MAC, "--issue", "52", "--issue", "28", "--ack", "123", OLD),
    ],
)
def test_outside_scope_rejected_by_cli(tmp_path, flags):
    with pytest.raises(SystemExit, match="2"):
        main(["--cache-dir", str(tmp_path), *flags])
    assert not list(tmp_path.iterdir())


def test_duplicate_issue_rejected_before_state_access(tmp_path):
    assert invoke(tmp_path, "--live", issues=(52, 52)) == 1
    assert not list(tmp_path.iterdir())
