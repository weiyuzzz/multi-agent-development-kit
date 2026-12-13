import json
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock

import jsonschema
import pytest

from madk_core import public_progress, review_inbox, review_watch
from madk_core.batch_review.__main__ import main


def read(root):
    folder = root / (root / "CURRENT").read_text().strip()
    schema = Path(__file__).resolve().parents[2] / "schemas" / "review-inbox"
    for kind in ("cursor", "report"):
        name = kind + ".json"
        data = json.loads((folder / name).read_text(encoding="utf-8"))
        jsonschema.validate(data, json.loads((schema / name).read_text()))
    return data, (folder / "summary.txt").read_text(encoding="utf-8")


@pytest.fixture
def api(monkeypatch):
    state = {"count": 2, "mode": "", "result": "success", "paths": []}

    def pr(n):
        return {
            "number": n,
            "state": "open",
            "draft": False,
            "title": "PRIVATE",
            "head": {"sha": f"{n:040x}"},
            "base": {"ref": "main" if n != 2 else "PRIVATE"},
        }

    def get(path):
        state["paths"].append(path)
        mode = state["mode"]
        if path.startswith("pulls?"):
            first = 1 if path.endswith("page=1") else 6
            last = min(first + 4, state["count"])
            return [pr(n) for n in range(first, last + 1)], last < state["count"]
        if path.startswith("pulls/"):
            row = pr(int(path.split("/")[-1]))
            if mode == "drift" and row["number"] == 2:
                row["head"]["sha"] = "f" * 40
            return row, False
        if path.startswith("actions/runs?"):
            n = int(path.split("head_sha=")[1][:40], 16)
            if n == 2 and mode == "rate":
                raise review_inbox.Incomplete("rate_limited")
            run = {
                "id": n,
                "run_attempt": 1,
                "head_sha": pr(n)["head"]["sha"],
                "event": "pull_request",
                "path": ".github/workflows/ci.yml",
                "pull_requests": [{"number": n}],
                "status": "completed",
                "conclusion": state["result"],
                "updated_at": datetime.now(UTC).isoformat(),
            }
            return {"total_count": 1, "workflow_runs": [run]}, False
        assert path.startswith("actions/runs/") and "/jobs?" in path
        n = int(path.split("/")[2])
        jobs = [
            {
                "run_id": n,
                "run_attempt": 1,
                "name": name,
                "status": "completed",
                "conclusion": state["result"],
                "head_sha": pr(n)["head"]["sha"],
            }
            for name in review_inbox.CELLS
        ]
        if mode == "missing" and n == 2:
            jobs.pop()
        return {"total_count": len(jobs), "jobs": jobs}, False

    monkeypatch.setattr(review_inbox, "_get", get)
    return state


def live(root):
    return main(["--live", "--output", str(root)])


def test_matrix_duplicate_and_change(api, tmp_path, capsys):
    assert live(tmp_path) == 0
    data, summary = read(tmp_path)
    one, two = data["items"]
    assert one["green"] and not two["green"]
    assert two["target"] == "other" and "非 main" in summary
    assert "PRIVATE" not in str(data) + capsys.readouterr().out
    assert live(tmp_path) == 0
    data, summary = read(tmp_path)
    assert all(row["change"] == "duplicate" for row in data["items"])
    assert "#1" not in summary
    api["result"] = "cancelled"
    assert live(tmp_path) == 0
    data, summary = read(tmp_path)
    assert all(not row["green"] and row["change"] == "status_changed" for row in data["items"])
    assert "#1" in summary and "#2" in summary


@pytest.mark.parametrize("mode", ["rate", "drift", "missing", "overflow"])
def test_partial_keeps_last_complete(api, tmp_path, mode, capsys):
    assert live(tmp_path) == 0
    current = (tmp_path / "CURRENT").read_bytes()
    previous = read(tmp_path)
    api.update(mode=mode, count=11 if mode == "overflow" else 3, paths=[])
    assert live(tmp_path) == 1
    assert "状态未知" in capsys.readouterr().out
    assert (tmp_path / "CURRENT").read_bytes() == current and read(tmp_path) == previous
    if mode == "rate":
        assert len(api["paths"]) == 5
    if mode == "overflow":
        assert len(api["paths"]) == 2


@pytest.mark.parametrize("count", [0, 10])
def test_limits_and_empty(api, tmp_path, count, capsys):
    api["count"] = count
    assert live(tmp_path) == 0
    assert len(api["paths"]) == (32 if count else 1)
    assert len(read(tmp_path)[0]["items"]) == count
    if not count:
        assert "开放 PR 为 0" in capsys.readouterr().out


def test_cache_never_connects(tmp_path, monkeypatch, capsys):
    cache = tmp_path / "cache"
    cache.mkdir()
    out = tmp_path / "reports"
    args = ["--cache-dir", str(cache), "--output", str(out)]
    monkeypatch.setattr(review_inbox, "_get", Mock(side_effect=AssertionError))
    assert main(args) == 1
    assert not (out / "CURRENT").exists()
    assert "状态未知" in capsys.readouterr().out
    row = {
        "number": 1,
        "title": "PRIVATE",
        "head_sha": "a" * 40,
        "updated_at": "2026-01-01T00:00:00Z",
    }
    monkeypatch.setattr(public_progress, "fetch", lambda: ([], [row]))
    public_progress.progress(cache, live=True)
    before = (cache / "progress.db").read_bytes()
    assert main(args) == 0
    data, summary = read(out)
    assert data["source"] == "cache" and "CI 未知" in summary
    assert (cache / "progress.db").read_bytes() == before
    assert main(["--cache-dir", str(cache), "--output", str(cache)]) == 2


def test_restart_and_exclusion(api, tmp_path, monkeypatch):
    assert live(tmp_path) == 0
    before = read(tmp_path)
    api["result"] = "failure"

    def interrupt(*args):
        count = len(api["paths"])
        assert live(tmp_path) == 2
        assert len(api["paths"]) == count
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(review_watch, "_save", interrupt)
        assert live(tmp_path) == 130
    assert read(tmp_path) == before
    assert live(tmp_path) == 0
    assert read(tmp_path)[0]["items"][0]["change"] == "status_changed"


@pytest.mark.parametrize(
    "options", [[], ["--liv"], ["--live", "--cache-dir", "cache"], ["--live", "--pr", "1"]]
)
def test_explicit_live_only(tmp_path, options, monkeypatch):
    monkeypatch.setattr(review_inbox, "observe", Mock(side_effect=AssertionError))
    with pytest.raises(SystemExit):
        main(["--output", str(tmp_path), *options])
