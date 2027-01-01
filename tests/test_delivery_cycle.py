import json
import sqlite3
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import jsonschema
import pytest

from madk_core import gsd_time, review_inbox
from madk_core.batch_review.__main__ import main as batch
from scripts import check_delivery as checks

ROOT = Path(__file__).resolve().parents[1]


def test_gsd_foreground_and_recovery(tmp_path, monkeypatch):
    def at(milliseconds, action, *args, task="475"):
        monkeypatch.setattr(gsd_time.time, "time_ns", lambda: milliseconds * 1_000_000)
        return gsd_time.track(tmp_path, task, action, *args)

    assert at(10, "start", "research")["elapsed_ms"]["code"] is None
    assert at(20, "start", "research")["active"]["started_ms"] == 10
    with pytest.raises(ValueError):
        at(20, "switch", "code", task="other")
    at(30, "switch", "code")
    with pytest.raises(ValueError):
        at(32, "switch", "rework")
    with pytest.raises(ValueError):
        at(23, "stop")
    at(40, "switch", "test")
    at(50, "switch", "rework", "defect")
    at(70, "switch", "test")
    at(90, "switch", "approval")
    at(100, "stop")
    at(120, "start", "code")
    assert at(200, "report")["elapsed_ms"]["code"] == 10
    report = at(240, "discard")
    assert report["discarded"] == 1
    assert report["intervals"]["test"] == 2
    assert report["elapsed_ms"] == {
        "research": 20,
        "code": 10,
        "test": 30,
        "rework": 20,
        "approval": 10,
    }
    assert report["rework_ms"] == {"defect": 20}
    assert report == at(250, "report")
    schema = json.loads((ROOT / "schemas/gsd-time.schema.json").read_text(encoding="utf8"))
    jsonschema.validate(report, schema)
    with pytest.raises(ValueError):
        at(200, "start", "code")


def test_gsd_cli_restart(tmp_path):
    def invoke(*args):
        return subprocess.run(
            [sys.executable, "-m", "madk_core.gsd_time", "--planning", str(tmp_path), *args],
            check=False,
            capture_output=True,
            text=True,
        )

    assert invoke("a", "start", "test").returncode == 0
    assert invoke("b", "start", "code").returncode == 2
    assert json.loads(invoke("a", "report").stdout)["active"]["phase"] == "test"
    assert invoke("a", "stop").returncode == 0
    assert invoke("a", "stop").returncode == 2
    assert invoke("b", "start", "code").returncode == 0


def pr(i):
    return {
        "number": i,
        "state": "open",
        "draft": i == 1,
        "head": {"sha": f"{i:040x}"},
        "base": {"ref": "main"},
    }


def test_small_batch_admits_ready_only(monkeypatch, capsys):
    records = [pr(i) for i in range(1, 22)]
    inspected = []

    def check(entry):
        i = entry["number"]
        inspected.append(i)
        return {
            "pr": i,
            "head": entry["head"]["sha"],
            "green": i > 2,
            "reasons": [] if i > 2 else ["ci_not_success"],
        }

    monkeypatch.setattr(review_inbox, "_get", lambda path: (records, False))
    monkeypatch.setattr(review_inbox, "_inspect", check)
    assert batch(["--live", "--next"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert inspected == [2, 3, 4, 5]
    assert result["skipped"] == [2] and result["partial"]
    assert [v["pr"] for v in result["candidates"]] == [3, 4, 5]
    assert len(review_inbox.ready_batch(1)["candidates"]) == 1
    with pytest.raises(SystemExit):
        batch(["--live", "--next", "4"])
    records[2]["base"]["ref"] = "other"
    assert batch(["--live", "--next"]) == 1
    assert not capsys.readouterr().out


def test_small_batch_aborts_on_drift_and_preserves_quota(monkeypatch):
    monkeypatch.setattr(review_inbox, "_get", lambda path: ([pr(i) for i in range(2, 23)], False))
    monkeypatch.setattr(
        review_inbox, "_inspect", lambda item: {"green": False, "reasons": ["missing_run"]}
    )
    result = review_inbox.ready_batch()
    assert result["partial"] and len(result["skipped"]) == 10 and not result["candidates"]
    monkeypatch.setattr(
        review_inbox, "_inspect", lambda item: {"green": False, "reasons": ["pr_drift"]}
    )
    with pytest.raises(review_inbox.Incomplete):
        review_inbox.ready_batch()


def test_verify_local_reuse_and_invalidation(tmp_path, monkeypatch):
    calls = []
    version = ["a"]
    monkeypatch.setattr(checks.tempfile, "mkdtemp", lambda **kwargs: str(tmp_path))
    monkeypatch.setattr(checks, "identity", lambda: ("tree", version[0]))
    monkeypatch.setattr(checks.subprocess, "run", lambda cmd, **kwargs: calls.append(cmd))
    checks.full(tmp_path, False)
    # The filesystem and wall clock can disagree immediately after a write.
    now = (tmp_path / "a.passed").stat().st_mtime
    monkeypatch.setattr(checks, "time", SimpleNamespace(time=lambda: now))
    checks.full(tmp_path, False)
    assert len(calls) == 2 and calls[1] == checks.COMPILE
    version[0] = "b"
    checks.full(tmp_path, False)
    assert len(calls) == 4
    marker = tmp_path / "b.passed"
    now = marker.stat().st_mtime + checks.MAX_AGE - 1
    checks.full(tmp_path, False)
    assert len(calls) == 4
    now += 1
    checks.full(tmp_path, False)
    assert len(calls) == 6
    now = marker.stat().st_mtime - 1
    checks.full(tmp_path, False)
    assert len(calls) == 8

    # A forced failure must invalidate a receipt that would otherwise be reused.
    now = marker.stat().st_mtime
    checks.full(tmp_path, False)
    assert len(calls) == 8

    def fail(*args, **kwargs):
        raise subprocess.CalledProcessError(1, args[0])

    monkeypatch.setattr(checks.subprocess, "run", fail)
    with pytest.raises(subprocess.CalledProcessError):
        checks.full(tmp_path, True)
    assert not (tmp_path / "b.passed").exists()
    monkeypatch.setattr(checks.subprocess, "run", lambda *a, **k: version.append("change"))
    monkeypatch.setattr(checks, "identity", lambda: ("tree", version[-1]))
    with pytest.raises(ValueError, match="changed"):
        checks.full(tmp_path, False)
    assert not (tmp_path / "b.passed").exists()


def test_full_excludes_desktop(tmp_path, monkeypatch):
    monkeypatch.setattr(checks, "git", lambda *args: str(tmp_path))
    state = tmp_path / "madk-local-checks"
    state.mkdir()
    db = sqlite3.connect(state / "exclusive.db")
    try:
        db.execute("BEGIN IMMEDIATE")
        for suite in ("desktop", "scales", "full"):
            assert checks.main([suite]) == 2
    finally:
        db.close()
    calls = []
    monkeypatch.setattr(checks.shutil, "which", lambda _: "npm")
    monkeypatch.setattr(checks.subprocess, "run", lambda cmd, **k: calls.append(cmd))
    assert checks.main(["desktop"]) == 0
    assert calls[-1] == ["node", "test/desktop.cjs", "--secondary"]


def test_no_reuse_with_dirty_tree_or_overrides(monkeypatch):
    monkeypatch.setattr(checks, "git", lambda *a: "dirty")
    with pytest.raises(ValueError, match="commit"):
        checks.identity()
    monkeypatch.setattr(checks, "git", lambda *a: "")
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k only_one")
    with pytest.raises(ValueError, match="overrides"):
        checks.identity()


def test_next_page(monkeypatch, capsys):
    queries = []

    def listing(path):
        queries.append(path)
        return [], False

    monkeypatch.setattr(review_inbox, "_get", listing)
    assert batch(["--live", "--next", "1", "--page", "2"]) == 0
    assert queries[0].endswith("per_page=10&page=2")
    assert json.loads(capsys.readouterr().out)["candidates"] == []
    with pytest.raises(SystemExit):
        batch(["--live", "--next", "--page", "0"])


def test_desktop_build_reuse():
    import yaml

    scripts = json.loads((ROOT / "desktop/package.json").read_text(encoding="utf8"))["scripts"]
    steps = yaml.safe_load(
        (ROOT / ".github/actions/desktop/action.yml").read_text(encoding="utf8")
    )["runs"]["steps"]
    commands = [step.get("run") for step in steps]
    assert commands.index("npm run test:desktop") < commands.index("npm run package:prepared")
    assert scripts["test:desktop"].startswith("npm run build && ")
    assert scripts["package:win"] == "npm run build && npm run package:prepared"
    assert "npm run build" not in scripts["package:prepared"]
