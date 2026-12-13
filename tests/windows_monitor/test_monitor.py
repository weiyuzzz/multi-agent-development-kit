import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from madk_core import public_progress as source
from madk_core import windows_monitor as monitor
from madk_core.windows_monitor.__main__ import main


@pytest.fixture
def state(tmp_path, monkeypatch):
    root = tmp_path / "前台 同步"
    monkeypatch.setattr(source, "fetch", lambda: ([], []))
    return root


def call(root, *args):
    return main([*args, "--state-dir", str(root)])


def test_offline(state, monkeypatch, capsys):
    monkeypatch.setattr(source, "fetch", lambda: pytest.fail("unexpected network"))
    for action in ("start", "status", "stop"):
        assert call(state, action) == int(action == "stop")
    assert "Issue 未知" in capsys.readouterr().out
    assert not state.exists()


@pytest.mark.parametrize(
    "args", [["--cycles", "4"], ["--interval", "119"], ["--cycles", "2"], ["--li"]]
)
def test_invalid(state, args):
    with pytest.raises(SystemExit):
        call(state, "start", *args)
    assert not state.exists()


def test_stop_and_restart(state, monkeypatch):
    def stop(_):
        assert call(state, "status") == 0
        assert call(state, "start", "--live") == 1
        assert call(state, "stop") == 0

    monkeypatch.setattr(monitor.time, "sleep", stop)
    assert call(state, "start", "--live", "--cycles", "2") == 0
    assert call(state, "stop") == 1
    assert call(state, "start", "--live") == 0


def test_interrupt(state, monkeypatch):
    def interrupt(_):
        raise KeyboardInterrupt

    monkeypatch.setattr(monitor.time, "sleep", interrupt)
    assert call(state, "start", "--live", "--cycles", "2") == 130
    assert call(state, "start", "--live") == 0


def test_cache_preserved(state, monkeypatch, capsys):
    assert call(state, "start", "--live") == 0
    before = source.progress(state)
    attempts = []

    def limited():
        attempts.append(1)
        raise source.Failed("rate_limited")

    monkeypatch.setattr(source, "fetch", limited)
    with closing(sqlite3.connect(state / "watch.db")) as lock:
        lock.execute("BEGIN IMMEDIATE")
        assert call(state, "start", "--live") == 1
        assert source.progress(state) == before
    assert call(state, "start", "--live", "--cycles", "3") == 1
    assert attempts == [1]
    assert "限流" in capsys.readouterr().out
    after = source.progress(state)
    assert after["observed_at"] == before["observed_at"] and after["stale"]


def test_crash(state):
    script = """import os,sys
from madk_core import public_progress as source
from madk_core.windows_monitor.__main__ import main
source.fetch=lambda: os._exit(77)
main()
"""
    assert call(state, "start", "--live") == 0
    before = source.progress(state)
    result = subprocess.run(
        [sys.executable, "-c", script, "start", "--state-dir", str(state), "--live"],
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src")},
        check=False,
    )
    assert result.returncode == 77
    assert source.progress(state)["observed_at"] == before["observed_at"]
    assert call(state, "stop") == 1
    assert call(state, "start", "--live") == 0
    assert source.progress(state)["complete"]


@pytest.mark.parametrize("name", ["monitor-control.db", "progress.db"])
def test_unknown_preserved(state, name):
    state.mkdir()
    original = state / name
    original.write_bytes(b"unrelated data")
    assert call(state, "stop") == 1
    assert call(state, "start", "--live") == 1
    assert original.read_bytes() == b"unrelated data"
