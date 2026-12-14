from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from queue import Queue
from unittest.mock import patch

import pytest

from madk_core.counter_session import supervised
from madk_core.session_control import Command, Target

A = Target("private", "worker", "assignment", "session")
B = replace(A, session_id="other")
PAUSE = Command(A, "sensitive", "direct", "pause")


def test_dual_channel(progress_probes):
    with supervised(A) as a, supervised(B) as b:
        assert a.counter.directory != b.counter.directory
        a.leader.leader_online = False
        with patch.object(a.counter, "request", wraps=a.counter.request) as request:
            with ThreadPoolExecutor(4) as pool:
                observations = list(pool.map(a.issue, [PAUSE] * 8))
            assert len(set(observations)) == 1
            first = observations[0]
            assert first.receipt.leader == "failed" and first.state == "paused"
            a.leader.leader_online = True
            synced = a.retry_sync(PAUSE)
            assert synced == a.issue(PAUSE) == a.retry_sync(PAUSE)
            assert synced.receipt.leader == "synced" and synced.receipt.attempts == 2
            assert request.call_count == 1
            assert "private" not in str(synced.public()) and "sensitive" not in str(synced.public())
        start = b.issue(Command(B, "one", "direct", "progress"))
        for key in progress_probes():
            if b.issue(Command(B, key, "direct", "progress")).count > start.count:
                break
        assert a.issue(Command(A, "one", "direct", "progress")).count == first.count
        resumed = a.issue(Command(A, "resume", "leader", "resume"))
        assert resumed.receipt.leader == "known" and resumed.receipt.attempts == 0
        for key in progress_probes():
            if a.issue(Command(A, key, "direct", "progress")).count > first.count:
                break
        for session, target in ((a, A), (b, B)):
            stop = Command(target, "stop", "leader", "stop")
            assert session.issue(stop).state == "exited"
            assert session.counter.child.returncode == 0


def test_invalid():
    with supervised(A) as a:
        for bad in (replace(PAUSE, target=B), replace(PAUSE, message="secret"),
                    replace(PAUSE, action="run")):
            with pytest.raises(ValueError):
                a.issue(bad)
        assert a.counter.state == "running"
        a.issue(PAUSE)
        with pytest.raises(ValueError):
            a.issue(replace(PAUSE, channel="leader"))


def test_missing_receipt(monkeypatch):
    with supervised(A) as a:
        monkeypatch.setattr(a.counter, "_replies", Queue())
        obs = a.issue(PAUSE, timeout=0.02)
        assert obs.state == obs.receipt.worker == "unknown" and obs.count is None
        assert a.issue(PAUSE) == obs
        with pytest.raises(ValueError):
            a.issue(Command(A, "new", "direct", "stop"))
    assert a.counter.child.poll() is not None
