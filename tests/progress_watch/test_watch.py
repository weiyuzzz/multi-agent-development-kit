import json
from datetime import UTC, datetime, timedelta

import pytest

from madk_core import public_progress
from madk_core.progress_watch import watch
from madk_core.progress_watch.__main__ import main
from madk_core.public_progress.github import Failed
from madk_core.public_progress.snapshot import read_snapshot

STAMP = "2026-02-01T00:00:00Z"


def rows(head="a" * 40):
    return (
        [{"number": 1, "title": "private-test-label", "updated_at": STAMP}],
        [{"number": 2, "title": "private-test-label", "updated_at": STAMP, "head_sha": head}],
    )


def test_offline_default_never_fetches_or_creates_cache(tmp_path, monkeypatch, capsys):
    def unexpected():
        pytest.fail("Unexpected network call")

    monkeypatch.setattr(public_progress, "fetch", unexpected)
    path = tmp_path / "cache"
    assert main(["--cache-dir", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "unknown"
    assert not path.exists()


@pytest.mark.parametrize(
    "args",
    [
        ["--live", "--cycles", "0"],
        ["--live", "--cycles", "4"],
        ["--live", "--interval", "119"],
        ["--live", "--interval", "inf"],
        ["--cycles", "2"],
    ],
)
def test_invalid_bounds_are_rejected(tmp_path, args):
    with pytest.raises(SystemExit) as error:
        main(["--cache-dir", str(tmp_path), *args])
    assert error.value.code == 2
    assert not list(tmp_path.iterdir())


def test_refresh_failure_then_recovery_with_fixed_clock(tmp_path, monkeypatch):
    now = datetime.fromisoformat(STAMP).astimezone(UTC)
    monkeypatch.setattr(public_progress, "_utc", lambda: now)
    inputs = iter([rows(), Failed("network_error"), rows("b" * 40)])

    def fetch():
        value = next(inputs)
        if isinstance(value, Failed):
            raise value
        return value

    emitted, waits, snapshots = [], [], []
    monkeypatch.setattr(public_progress, "fetch", fetch)

    def wait(seconds):
        nonlocal now
        waits.append(seconds)
        snapshots.append(read_snapshot(tmp_path))
        now += timedelta(seconds=seconds)

    assert watch(tmp_path, emit=emitted.append, live=True, cycles=3, wait=wait) == 0
    assert waits == [120, 120]
    assert [row["status"] for row in emitted] == ["fresh", "stale", "fresh"]
    assert emitted[1]["error_code"] == "network_error"
    assert emitted[1]["observed_at"] == emitted[0]["observed_at"]
    assert emitted[1]["last_attempt_at"] != emitted[0]["last_attempt_at"]
    assert snapshots[0]["pull_requests"] == snapshots[1]["pull_requests"]
    assert read_snapshot(tmp_path)["pull_requests"][0]["head_sha"] == "b" * 40
    assert "private-test-label" not in json.dumps(emitted)
    assert "head_sha" not in json.dumps(emitted)


@pytest.mark.parametrize(("code", "calls"), [("rate_limited", 1), ("timeout", 3)])
def test_retry_limits(tmp_path, monkeypatch, code, calls):
    def fetch():
        raise Failed(code)

    output, waits = [], []
    monkeypatch.setattr(public_progress, "fetch", fetch)
    assert watch(tmp_path, emit=output.append, live=True, cycles=3, wait=waits.append) == 1
    assert [row["error_code"] for row in output] == [code] * calls
    assert waits == [120] * (calls - 1)


def test_same_directory_is_exclusive_across_wait(tmp_path, monkeypatch):
    monkeypatch.setattr(public_progress, "fetch", rows)
    rejected = []

    def wait(seconds):
        alias = tmp_path / "."
        assert watch(alias, emit=rejected.append, live=True) == 1

    assert watch(tmp_path, emit=lambda _: None, live=True, cycles=2, wait=wait) == 0
    assert rejected[0]["error_code"] == "busy"
    assert watch(tmp_path, emit=lambda _: None, live=True) == 0


def test_interrupted_fetch_preserves_snapshot_and_releases_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(public_progress, "fetch", rows)
    assert watch(tmp_path, emit=lambda _: None, live=True) == 0
    previous = read_snapshot(tmp_path)

    def interrupted():
        raise KeyboardInterrupt

    monkeypatch.setattr(public_progress, "fetch", interrupted)
    output = []
    assert watch(tmp_path, emit=output.append, live=True) == 130
    assert output[-1]["error_code"] == "interrupted"
    cache = read_snapshot(tmp_path)
    assert (cache["status"], cache["error_code"]) == ("stale", "unconfirmed")
    assert cache["observed_at"] == previous["observed_at"]
    assert cache["pull_requests"] == previous["pull_requests"]

    monkeypatch.setattr(public_progress, "fetch", rows)
    assert watch(tmp_path, emit=lambda _: None, live=True) == 0
    assert read_snapshot(tmp_path)["status"] == "fresh"


def test_stop_between_rounds_avoids_extra_refresh(tmp_path, monkeypatch):
    calls = []

    def fetch():
        calls.append(1)
        return rows()

    def interrupted(_):
        raise KeyboardInterrupt

    monkeypatch.setattr(public_progress, "fetch", fetch)
    assert watch(tmp_path, emit=lambda _: None, live=True, cycles=2, wait=interrupted) == 130
    assert len(calls) == 1
    assert read_snapshot(tmp_path)["status"] == "fresh"
