import os
import subprocess
import sys
from datetime import timedelta
from pathlib import Path
from time import monotonic, sleep

import pytest

from madk_core import local_launcher as app
from madk_core import public_progress as source
from madk_core import windows_monitor
from madk_core.web_read_api.progress import read_snapshot


@pytest.fixture
def root(tmp_path, monkeypatch):
    directory = tmp_path / "工作台 缓存"
    monkeypatch.setattr(source, "fetch", lambda: ([], []))
    # A refresh must be distinguishable even on the same wall-clock tick.
    seed_time = source._utc() - timedelta(minutes=1)
    with monkeypatch.context() as patch:
        patch.setattr(source, "_utc", lambda: seed_time)
        assert source.progress(directory, live=True)["complete"]
    return directory


@pytest.fixture
def fake_network(monkeypatch):
    real = subprocess.Popen

    def spawn(args, **kwargs):
        assert args[2] == "madk_core.local_launcher.worker"
        script = """import os,runpy
from madk_core import public_progress as source
def fetch():
    mode=os.environ["MADK_TEST_RESULT"]
    if mode=="crash":
        os._exit(71)
    if mode=="limited":
        raise source.Failed("rate_limited")
    return [],[]
source.fetch=fetch
runpy.run_module("madk_core.local_launcher.worker",run_name="__main__")
"""
        return real(
            [sys.executable, "-c", script, *args[3:]],
            **kwargs,
            env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src")},
        )

    monkeypatch.setenv("MADK_TEST_RESULT", "ok")
    monkeypatch.setattr(subprocess, "Popen", spawn)


@pytest.mark.parametrize("cycles,interval,live", [(1, 120, False), (4, 120, True), (1, 119, True)])
def test_require_explicit_bounded_sync(root, cycles, interval, live):
    with (
        pytest.raises(app.LaunchError),
        app.workbench(root, root, live=live, concurrent=True, cycles=cycles, interval=interval),
    ):
        pytest.fail()


@pytest.mark.parametrize("result,code", [("crash", 71), ("limited", 1)])
def test_failed_monitor_keeps_cache(root, fake_network, monkeypatch, result, code):
    before = read_snapshot(root)
    monkeypatch.setenv("MADK_TEST_RESULT", result)
    with app.background(root, 3, 120) as child:
        assert child.wait(timeout=15) == code
    after = read_snapshot(root)
    assert after["observed_at"] == before["observed_at"]
    assert after["issues"] == before["issues"]
    assert after["error_code"] == ("unconfirmed" if code == 71 else "rate_limited")


def test_unrelated_monitor_not_stopped(root, fake_network):
    before = read_snapshot(root)
    with windows_monitor._lock(root) as held:
        assert held
        with app.background(root, 1, 120) as child:
            assert child.wait(timeout=15) == 1
        with windows_monitor._lock(root) as available:
            assert not available
    assert read_snapshot(root) == before


def test_interrupt_during_interval(root, fake_network):
    before = read_snapshot(root)["observed_at"]
    with pytest.raises(KeyboardInterrupt), app.background(root, 2, 120) as child:
        deadline = monotonic() + 15
        while read_snapshot(root)["observed_at"] == before:
            assert monotonic() < deadline and child.poll() is None
            sleep(0.05)
        raise KeyboardInterrupt
    assert child.poll() is not None
    assert read_snapshot(root)["complete"]
    with windows_monitor._lock(root) as free:
        assert free


def test_duplicate_launcher(tmp_path, root, monkeypatch):
    monkeypatch.setattr(app, "load_build", lambda _: None)
    monkeypatch.setattr("madk_core.web_read_api.load_build", lambda _: {})
    options = {"concurrent": True, "live": True, "browser_session": True}
    with app.workbench(root, tmp_path / "build", **options) as demo:
        assert demo.pairing
        with pytest.raises(app.LaunchError), app.workbench(root, tmp_path / "build", **options):
            pytest.fail()


def test_parent_pipe_lost(root, fake_network):
    before = read_snapshot(root)["observed_at"]
    with app.background(root, 2, 120) as child:
        deadline = monotonic() + 15
        while read_snapshot(root)["observed_at"] == before:
            assert monotonic() < deadline and child.poll() is None
            sleep(0.05)
        # Losing the last writer is the same EOF as abrupt parent exit.
        child.stdin.close()
        assert child.wait(timeout=10) == 130
    assert read_snapshot(root)["complete"]
