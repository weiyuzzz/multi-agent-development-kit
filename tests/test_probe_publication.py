"""Offline probes use the actual Worker, local files and Leader projection."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest

from madk_core import auto_worker
from madk_core.leader_status import _attach_quota_snapshot
from madk_core.quota_scheduling import suggest_schedule


def probe(root, device):
    args = SimpleNamespace(
        state_dir=root / device, heartbeat_dir=root, device=device, quota_snapshot=root / "quota"
    )
    auto_worker.probe(args, "project", "shared")


@pytest.fixture
def offline(monkeypatch):
    def connect(state, **kwargs):
        used = {"seed": 60, "A": 10, "B": 92}[state.name]
        reply = {
            "account": {"type": "chatgpt", "email": "test@example.invalid"},
            "rateLimits": {"secondary": {"usedPercent": used, "resetsAt": 4102444800}},
        }
        return nullcontext(SimpleNamespace(call=lambda method, params: reply))

    monkeypatch.setattr(auto_worker, "connect", connect)


@pytest.mark.parametrize("same_time", [False, True])
def test_slow_probe_cannot_erase_low_or_conflicting_reading(
    tmp_path, offline, monkeypatch, same_time
):
    probe(tmp_path, "seed")
    path = tmp_path / "quota/shared.json"
    row = json.loads(path.read_text())
    row["observed_at"] = "2020-01-01T00:00:00Z"
    path.write_text(json.dumps(row))
    read = Path.read_text
    stalled, started, release = Event(), Event(), Event()

    def pause_after_read(target, *args, **kwargs):
        result = read(target, *args, **kwargs)
        if target == path and not stalled.is_set():
            stalled.set()
            assert release.wait(10)
        return result

    build = auto_worker.build_quota_summaries

    def capture(readings, accounts):
        reading = readings[0]
        if reading["value"] == 8:
            started.set()
        second = "01" if same_time or reading["value"] == 90 else "02"
        reading["observed_at"] = f"2020-01-01T00:00:{second}Z"
        return build(readings, accounts)

    monkeypatch.setattr(Path, "read_text", pause_after_read)
    monkeypatch.setattr(auto_worker, "build_quota_summaries", capture)
    with ThreadPoolExecutor(2) as pool:
        a = pool.submit(probe, tmp_path, "A")
        try:
            assert stalled.wait(5)
            b = pool.submit(probe, tmp_path, "B")
            assert started.wait(5)  # App Server calls must stay outside the publication lock.
            with pytest.raises(TimeoutError):
                b.result(timeout=0.25)
        finally:
            release.set()
        a.result()
        b.result()

    agents = [{"agent_id": name, "account_id": "shared"} for name in ("A", "B")]
    workers = [{"worker": name, "registration": "enabled"} for name in ("A", "B")]
    _attach_quota_snapshot(workers, agents, path.parent)
    for worker in workers:
        assert worker["quota"]["state"] == ("conflict" if same_time else "known")
        assert worker["quota"].get("remaining_percent") == (None if same_time else 8)
    assert not suggest_schedule(workers, accounts={"A": "shared", "B": "shared"})["available"]


def test_cancelled_replace_preserves_snapshot_and_allows_retry(tmp_path, offline, monkeypatch):
    probe(tmp_path, "seed")
    target = tmp_path / "quota/shared.json"
    old = target.read_bytes()
    replace = os.replace

    def cancel(source, destination):
        if Path(destination) == target:
            assert Path(source).parent == target.parent
            assert json.loads(Path(source).read_bytes())["remaining_percent"] == 8
            assert target.read_bytes() == old
            raise PermissionError("replacement denied")
        return replace(source, destination)

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", cancel)
        with pytest.raises(PermissionError, match="replacement denied"):
            probe(tmp_path, "B")
    assert target.read_bytes() == old
    assert list(target.parent.iterdir()) == [target]
    assert len(list(tmp_path.glob("madk-heartbeat-*.json"))) == 1
    probe(tmp_path, "B")
    assert json.loads(target.read_bytes())["remaining_percent"] == 8


def test_linked_lock_is_rejected_before_publishing(tmp_path, offline):
    other = tmp_path / "unrelated"
    other.touch()
    (tmp_path / ".madk-worker-quota.lock").hardlink_to(other)
    with pytest.raises(ValueError, match="lock"):
        probe(tmp_path, "A")
    assert other.read_bytes() == b""
    assert not (tmp_path / "quota/shared.json").exists()
