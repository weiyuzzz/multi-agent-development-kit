import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock

import jsonschema
import pytest

from madk_core import public_progress, review_inbox
from madk_core import review_watch as watch
from madk_core.review_watch.__main__ import main

ARGS = ["--live", "--pr", "101", "--output"]


def files(root):
    current = root / (root / "CURRENT").read_text().strip()
    report = json.loads((current / "report.json").read_text(encoding="utf8"))
    schema = Path(__file__).resolve().parents[2] / "schemas" / "review-inbox" / "report.json"
    jsonschema.validate(report, json.loads(schema.read_text(encoding="utf8")))
    return current, report, (current / "summary.txt").read_text(encoding="utf8")


@pytest.fixture
def api(monkeypatch):
    state = {"sha": "a" * 40, "status": "success", "mode": ""}

    def get(path):
        sha = state["sha"]
        mode = state["mode"]
        if path == "pulls/101":
            if mode == "drift" and state.get("jobs"):
                sha = "b" * 40
            return {
                "number": 101,
                "head": {"sha": sha},
                "state": "open",
                "draft": True,
                "base": {"ref": "main"},
                "title": "PRIVATE",
            }, False
        if path.startswith("actions/runs?"):
            if mode == "rate":
                raise review_inbox.Incomplete("rate_limited")
            age = timedelta(days=2 if mode == "stale" else 0)
            run = {
                "id": 7,
                "head_sha": sha,
                "event": "pull_request",
                "pull_requests": [{"number": 101}],
                "path": ".github/workflows/ci.yml",
                "run_attempt": 1,
                "status": "completed",
                "conclusion": state["status"],
                "updated_at": (datetime.now(UTC) - age).isoformat(),
            }
            return {"total_count": 1, "workflow_runs": [run]}, False
        assert path.startswith("actions/runs/7/jobs?")
        state["jobs"] = True
        jobs = [
            {
                "name": name,
                "run_id": 7,
                "head_sha": sha,
                "run_attempt": 1,
                "status": "completed",
                "conclusion": state["status"],
            }
            for name in review_inbox.CELLS
        ]
        if mode == "partial":
            jobs.pop()
        return {"total_count": len(jobs), "jobs": jobs}, mode == "page"

    monkeypatch.setattr(review_inbox, "_get", get)
    return state


def test_changes_restart_and_schema(api, tmp_path, capsys):
    args = [*ARGS, str(tmp_path)]
    for sha, status, change in [
        ("a", "success", "new"),
        ("a", "success", "duplicate"),
        ("b", "success", "updated"),
        ("b", "failure", "status_changed"),
        ("b", "failure", "duplicate"),
    ]:
        api.update(sha=sha * 40, status=status)
        assert main(args) == 0
        current, report, summary = files(tmp_path)
        row = report["items"][0]
        assert row["change"] == change
        assert row["green"] == (status == "success")
        assert ("#101" in summary) == (change != "duplicate")
        assert summary in capsys.readouterr().out
        for path in current.iterdir():
            assert "PRIVATE" not in path.read_text(encoding="utf8")


@pytest.mark.parametrize("mode", ["drift", "rate", "partial", "page", "stale"])
def test_unknown_stops_and_preserves(api, tmp_path, mode, monkeypatch, capsys):
    args = [*ARGS, str(tmp_path)]
    assert main(args) == 0
    first, _, _ = files(tmp_path)
    saved = {p: p.read_bytes() for p in first.iterdir()}
    api.update(mode=mode, jobs=False)
    monkeypatch.setattr(watch.time, "sleep", lambda _: pytest.fail("unexpected retry"))
    assert main([*args, "--cycles", "2"]) == 1
    assert "未知" in capsys.readouterr().out
    assert files(tmp_path)[0] == first
    assert all(p.read_bytes() == data for p, data in saved.items())


@pytest.mark.parametrize("step", ["report", "summary", "cursor", "publish"])
def test_interruption_replays_uncommitted_change(api, tmp_path, step, monkeypatch):
    args = [*ARGS, str(tmp_path)]
    assert main(args) == 0
    first = files(tmp_path)
    api["sha"] = "b" * 40
    write = watch._write
    replace = watch.os.replace

    def fail_write(path, text):
        if path.stem == step:
            raise KeyboardInterrupt
        write(path, text)

    def fail_replace(src, dst):
        if (step == "publish" and dst.name == "CURRENT") or (
            step == "cursor" and dst.name == "cursor.json"
        ):
            raise OSError("private")
        replace(src, dst)

    with monkeypatch.context() as m:
        m.setattr(watch, "_write", fail_write)
        m.setattr(watch.os, "replace", fail_replace)
        assert main(args) == (130 if step in ("summary", "report") else 2)
    assert files(tmp_path) == first
    assert main(args) == 0
    assert files(tmp_path)[1]["items"][0]["change"] == "updated"


def test_exclusive_during_wait(api, tmp_path, monkeypatch, capsys):
    args = [*ARGS, str(tmp_path)]
    waits = []

    def wait(seconds):
        waits.append(seconds)
        assert main(args) == 2

    monkeypatch.setattr(watch.time, "sleep", wait)
    assert main([*args, "--cycles", "2"]) == 0
    assert waits == [120]
    assert capsys.readouterr().out.count("#101") == 1
    assert files(tmp_path)[1]["items"][0]["change"] == "duplicate"


def test_offline_cache_and_stale(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    cache.mkdir()
    root = tmp_path / "out"
    args = ["--cache-dir", str(cache), "--output", str(root)]
    monkeypatch.setattr(review_inbox, "_get", lambda _: pytest.fail("network"))
    row = {
        "number": 101,
        "head_sha": "a" * 40,
        "title": "PRIVATE",
        "updated_at": "2026-01-01T00:00:00Z",
    }
    monkeypatch.setattr(public_progress, "fetch", lambda: ([], [row]))
    public_progress.progress(cache, live=True)
    data = (cache / "progress.db").read_bytes()
    assert main(args) == 0
    first = files(root)
    assert "CI 未知" in first[2]
    assert not first[1]["items"][0]["green"]
    monkeypatch.setattr(public_progress, "_utc", lambda: datetime.now(UTC) + timedelta(hours=1))
    assert main(args) == 1
    assert files(root) == first
    assert (cache / "progress.db").read_bytes() == data


@pytest.mark.parametrize(
    "args",
    [
        ["--live"],
        ["--pr", "1", "--cache-dir", "cache"],
        ["--live", "--pr", "0"],
        ["--live", "--pr", "101", "--interval", "119"],
    ],
)
def test_bad_options_never_fetch(tmp_path, args, monkeypatch):
    monkeypatch.setattr(watch, "observe", Mock(side_effect=AssertionError))
    assert main(["--output", str(tmp_path), *args]) == 2


def test_cycle_limit(tmp_path):
    with pytest.raises(SystemExit):
        main([*ARGS, str(tmp_path), "--cycles", "3"])


def test_broken_pointer_fails_closed(tmp_path, monkeypatch):
    monkeypatch.setattr(watch, "observe", Mock(side_effect=AssertionError))
    (tmp_path / "CURRENT").write_text("../outside")
    assert main([*ARGS, str(tmp_path)]) == 2
