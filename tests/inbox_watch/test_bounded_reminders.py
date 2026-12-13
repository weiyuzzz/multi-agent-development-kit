import pytest

from madk_core import assignment_inbox, inbox_watch
from madk_core.inbox_watch.__main__ import main

OLDER = "2026-12-13T00:00:00Z"
NEWER = "2026-12-13T00:00:01Z"


def packet(comment_id=123, *, updated_at=OLDER, reserved=False):
    stage = "Reserved 预留" if reserved else "首项执行"
    return {
        "id": comment_id,
        "updated_at": updated_at,
        "user": {"id": assignment_inbox.LEADER_ID, "login": "weiyuzzz"},
        "body": f"### Leader 派单 · MADK-52-R7 · {stage} · 8 点\n指定 Mac @JohnBrown-31243，Refs #52。",
    }


def seed(directory, *items):
    return assignment_inbox.inspect(directory, live=True, reader=lambda *_: (list(items), None))


def invoke(directory, *args):
    return main(["--cache-dir", str(directory), *args])


@pytest.mark.parametrize(
    "arguments",
    [
        ("--rounds", "2"),
        ("--live", "--rounds", "4"),
        ("--live", "--interval", "119"),
        ("--live", "--ack", "123", OLDER),
        ("--ack", "123", "2026-13-13T00:00:00Z"),
    ],
)
def test_cli_rejects_invalid_ranges_and_ack(tmp_path, arguments):
    with pytest.raises(SystemExit, match="2"):
        invoke(tmp_path, *arguments)
    assert not list(tmp_path.iterdir())


def test_default_is_read_only_offline(tmp_path, monkeypatch, capsys):
    def network(*_):
        pytest.fail("offline invocation attempted a network request")

    monkeypatch.setattr(assignment_inbox.http.client, "HTTPSConnection", network)
    assert invoke(tmp_path) == 0
    assert not list(tmp_path.iterdir())
    seed(tmp_path, packet(reserved=True))
    assert invoke(tmp_path) == 0
    assert not (tmp_path / inbox_watch.STATE).exists()
    output = capsys.readouterr().out
    assert "缓存（历史观察） · 预留" in output
    assert "issues/52#issuecomment-123" in output


def test_two_rounds_use_fresh_only_for_new_versions(tmp_path, monkeypatch, capsys):
    calls, delays = [], []

    def inspect(directory, *, live=False):
        if live:
            calls.append(live)
            return seed(directory, packet(), packet(124, reserved=True))
        return assignment_inbox.inspect(directory)

    monkeypatch.setattr(inbox_watch, "inspect", inspect)
    monkeypatch.setattr(inbox_watch.time, "sleep", delays.append)
    assert invoke(tmp_path, "--live", "--rounds", "2") == 0
    assert len(calls) == 2 and delays == [120]
    output = capsys.readouterr().out
    assert "检查第 2/2 轮" in output
    assert output.count("本轮发现 · 首项候选") == 1
    assert output.count("本轮发现 · 预留") == 1
    assert invoke(tmp_path) == 0
    assert capsys.readouterr().out.count("缓存（历史观察）") == 2


def test_invalid_ack_keeps_pending_and_valid_ack_is_version_specific(tmp_path, capsys):
    seed(tmp_path, packet())
    assert invoke(tmp_path, "--ack", "123", NEWER) == 1
    assert "找不到该版本" in capsys.readouterr().err
    assert invoke(tmp_path) == 0
    assert OLDER in capsys.readouterr().out
    assert invoke(tmp_path, "--ack", "123", OLDER) == 0
    assert "已在本地标记已读" in capsys.readouterr().out
    seed(tmp_path, packet(updated_at=NEWER, reserved=True))
    assert invoke(tmp_path) == 0
    output = capsys.readouterr().out
    assert NEWER in output and OLDER not in output


def test_rate_limit_stops_early_without_retry_and_preserves_cache(tmp_path, monkeypatch, capsys):
    seed(tmp_path, packet())
    calls = []

    def rate_limited(directory, *, live=False):
        if live:
            calls.append(live)
            return {"status": "unknown", "error_code": "rate_limited", "candidates": []}
        return assignment_inbox.inspect(directory)

    monkeypatch.setattr(inbox_watch, "inspect", rate_limited)
    monkeypatch.setattr(inbox_watch.time, "sleep", lambda *_: pytest.fail("rate limit retried"))
    assert invoke(tmp_path, "--live", "--rounds", "3") == 1
    assert len(calls) == 1
    output = capsys.readouterr().out
    assert "在线状态未知" in output and "限流，已停止检查" in output
    assert "缓存（历史观察）" in output and "本轮发现" not in output
    assert invoke(tmp_path) == 0
    assert OLDER in capsys.readouterr().out


def test_transient_failure_recovers_on_next_scheduled_round(tmp_path, monkeypatch, capsys):
    calls = []

    def inspect(directory, *, live=False):
        if not live:
            return assignment_inbox.inspect(directory)
        calls.append(live)
        if len(calls) == 1:
            return {"status": "unknown", "error_code": "io_error", "candidates": []}
        return seed(directory, packet())

    monkeypatch.setattr(inbox_watch, "inspect", inspect)
    monkeypatch.setattr(inbox_watch.time, "sleep", lambda *_: None)
    assert invoke(tmp_path, "--live", "--rounds", "2") == 0
    output = capsys.readouterr().out
    assert "在线状态未知（io_error）" in output
    assert "本轮发现 · 首项候选" in output


def test_interrupt_after_inbox_commit_recovers_both_unread_revisions(tmp_path, monkeypatch, capsys):
    seed(tmp_path, packet())

    def inspect(directory, *, live=False):
        if live:
            seed(directory, packet(updated_at=NEWER, reserved=True))
            raise KeyboardInterrupt
        return assignment_inbox.inspect(directory)

    monkeypatch.setattr(inbox_watch, "inspect", inspect)
    assert invoke(tmp_path, "--live") == 130
    assert "已中断" in capsys.readouterr().err
    assert invoke(tmp_path) == 0
    output = capsys.readouterr().out
    assert OLDER in output and NEWER in output
    assert invoke(tmp_path, "--ack", "123", NEWER) == 0
    capsys.readouterr()
    assert invoke(tmp_path) == 0
    output = capsys.readouterr().out
    assert OLDER in output and NEWER not in output


def test_exclusion_prevents_second_online_instance_or_ack(tmp_path, monkeypatch, capsys):
    seed(tmp_path, packet())

    def inspect(directory, *, live=False):
        if live:
            assert invoke(directory, "--live") == 1
            assert invoke(directory, "--ack", "123", OLDER) == 1
        return assignment_inbox.inspect(directory)

    monkeypatch.setattr(inbox_watch, "inspect", inspect)
    assert invoke(tmp_path, "--live") == 0
    assert capsys.readouterr().err.count("已有提醒检查或本地确认正在运行") == 2
    assert invoke(tmp_path, "--ack", "123", OLDER) == 0


def test_interrupt_between_rounds_releases_lock_and_keeps_pending(tmp_path, monkeypatch, capsys):
    def inspect(directory, *, live=False):
        return seed(directory, packet()) if live else assignment_inbox.inspect(directory)

    def interrupt(*_):
        raise KeyboardInterrupt

    monkeypatch.setattr(inbox_watch, "inspect", inspect)
    monkeypatch.setattr(inbox_watch.time, "sleep", interrupt)
    assert invoke(tmp_path, "--live", "--rounds", "2") == 130
    output = capsys.readouterr().out
    assert "检查第 2/2 轮" not in output
    assert invoke(tmp_path, "--ack", "123", OLDER) == 0


def test_offline_recovers_from_interrupted_initialization(tmp_path, capsys):
    seed(tmp_path, packet())
    (tmp_path / inbox_watch.STATE).touch()
    assert invoke(tmp_path) == 0
    assert OLDER in capsys.readouterr().out
    assert (tmp_path / inbox_watch.STATE).stat().st_size == 0
    assert invoke(tmp_path, "--ack", "123", OLDER) == 0
    capsys.readouterr()
    assert invoke(tmp_path) == 0
    assert OLDER not in capsys.readouterr().out
