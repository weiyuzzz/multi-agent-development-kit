import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock
from urllib.error import HTTPError

import jsonschema
import pytest

from madk_core import public_progress
from madk_core import review_inbox as box
from madk_core.review_inbox import __main__ as cli

SHA = "a" * 40


def validate(name, data):
    path = Path(__file__).resolve().parents[2] / "schemas" / "review-inbox" / f"{name}.json"
    jsonschema.validate(data, json.loads(path.read_text(encoding="utf8")))


@pytest.fixture
def api(monkeypatch):
    pr = {
        "number": 89,
        "head": {"sha": SHA},
        "draft": True,
        "state": "open",
        "base": {"ref": "main"},
        "title": "PRIVATE",
    }
    run = {
        "id": 7,
        "head_sha": SHA,
        "status": "completed",
        "conclusion": "success",
        "run_attempt": 1,
        "pull_requests": [{"number": 89}],
        "path": ".github/workflows/ci.yml",
        "event": "pull_request",
        "updated_at": datetime.now(UTC).isoformat(),
    }
    jobs = [
        {
            "name": name,
            "run_id": 7,
            "run_attempt": 1,
            "head_sha": SHA,
            "conclusion": "success",
            "status": "completed",
        }
        for name in box.CELLS
    ]
    data = {"pr": pr, "run": run, "jobs": jobs}

    def get(path):
        if path.startswith("pulls?"):
            return [pr], False
        if path == "pulls/89":
            return data.get("after", pr), False
        if path.startswith("actions/runs?"):
            assert pr["head"]["sha"] in path
            return {"total_count": 1, "workflow_runs": [run]}, False
        assert path.startswith("actions/runs/7/jobs?")
        return {"total_count": len(jobs), "jobs": jobs}, data.get("more", False)

    monkeypatch.setattr(box, "_get", get)
    return data


@pytest.mark.parametrize(
    "kind",
    [
        "missing",
        "cancelled",
        "pending",
        "stale",
        "drift",
        "wrong_run",
        "wrong_job",
        "duplicate",
        "more",
        "closed",
        "target",
        "wrong_attempt",
        "cancelled_run",
    ],
)
def test_fail_closed(api, kind):
    jobs = api["jobs"]
    run = api["run"]
    if kind == "missing":
        jobs.pop()
    elif kind == "cancelled":
        jobs[0]["conclusion"] = "cancelled"
    elif kind == "pending":
        jobs[0]["status"] = "in_progress"
    elif kind == "stale":
        run["updated_at"] = (datetime.now(UTC) - timedelta(days=2)).isoformat()
    elif kind == "drift":
        api["after"] = {**api["pr"], "head": {"sha": "b" * 40}}
    elif kind == "wrong_run":
        run["head_sha"] = "b" * 40
    elif kind == "wrong_job":
        jobs[0]["head_sha"] = "b" * 40
    elif kind == "duplicate":
        jobs.append(jobs[0])
    elif kind == "more":
        api["more"] = True
    elif kind == "closed":
        api["pr"]["state"] = "closed"
    elif kind == "target":
        api["pr"]["base"]["ref"] = "PRIVATE"
    elif kind == "wrong_attempt":
        run["run_attempt"] = 2
    else:
        run["conclusion"] = "cancelled"
    report = box.observe(live=True, number=None if kind == "drift" else 89)
    row = report["items"][0]
    assert not row["green"] and len(row["reasons"]) > 1
    assert "PRIVATE" not in json.dumps(report)


def test_restart(api, tmp_path, monkeypatch, capsys):
    path = tmp_path / "cursor"
    args = ["--live", "--cursor", str(path)]

    def read(code=0):
        assert cli.main(args) == code
        out = capsys.readouterr().out
        assert "PRIVATE" not in out
        report = json.loads(out)
        validate("report", report)
        return report["items"][0]

    first = read()
    assert first["green"] and first["change"] == "new"
    validate("cursor", json.loads(path.read_text()))
    assert read()["change"] == "duplicate"
    api["jobs"][1]["conclusion"] = "cancelled"
    assert read()["change"] == "status_changed"
    before = path.read_bytes()
    api["pr"]["head"]["sha"] = "b" * 40
    with monkeypatch.context() as m:
        m.setattr(cli.os, "replace", Mock(side_effect=OSError("PRIVATE")))
        assert read(2)["change"] == "updated"
    assert path.read_bytes() == before
    assert read()["change"] == "updated"
    assert read()["change"] == "duplicate"


@pytest.mark.parametrize("status", [429, 403, 302, None])
def test_transport(monkeypatch, status, tmp_path, capsys):
    opener = Mock()
    opener.open.side_effect = (
        HTTPError("PRIVATE", status, "", {}, None) if status else TimeoutError()
    )
    monkeypatch.setattr(box, "build_opener", lambda handler: opener)
    path = tmp_path / "cursor"
    assert cli.main(["--live", "--cursor", str(path)]) == 1
    out = capsys.readouterr().out
    assert "PRIVATE" not in out and not path.exists()
    assert json.loads(out)["error"] == (
        {429: "rate_limited", 403: "rate_limited", 302: "http_error"}.get(status, "network_error")
    )
    opener.open.assert_called_once_with(
        f"https://api.github.com/repos/{box.REPO}/pulls?state=open&sort=created&direction=asc&per_page=5&page=1",
        timeout=8,
    )
    assert box.NoRedirect().redirect_request() is None


def test_cache(monkeypatch, tmp_path, capsys):
    cache = tmp_path / "progress"
    cache.mkdir()
    monkeypatch.setattr(
        public_progress,
        "fetch",
        lambda: (
            [],
            [
                {
                    "number": 89,
                    "title": "PRIVATE",
                    "head_sha": SHA,
                    "updated_at": "2026-01-01T00:00:00Z",
                }
            ],
        ),
    )
    public_progress.progress(cache, live=True)
    monkeypatch.setattr(box, "_get", lambda path: pytest.fail("unexpected live request"))
    before = (cache / "progress.db").read_bytes()
    args = ["--cache-dir", str(cache), "--cursor", str(tmp_path / "seen")]
    assert cli.main(args) == 0
    out = capsys.readouterr().out
    assert "PRIVATE" not in out
    report = json.loads(out)
    validate("report", report)
    row = report["items"][0]
    assert row["head"] == SHA and not row["green"] and row["draft"] is None
    assert before == (cache / "progress.db").read_bytes()
    monkeypatch.setattr(public_progress, "_utc", lambda: datetime.now(UTC) + timedelta(days=1))
    assert cli.main(args) == 1
    assert json.loads(capsys.readouterr().out)["error"] == "stale_or_missing_cache"
    with pytest.raises(SystemExit):
        cli.main([*args, "--pr", "89"])


def test_page_limit(monkeypatch):
    get = Mock(return_value=([], True))
    monkeypatch.setattr(box, "_get", get)
    assert box.observe(live=True)["error"] == "page_limit"
    assert get.call_count == 2


def test_invalid_cursor(tmp_path):
    path = tmp_path / "other"
    path.write_text("other")
    assert cli.main(["--live", "--cursor", str(path)]) == 2
    assert path.read_text() == "other"


def test_interrupted_output_does_not_advance(api, tmp_path, monkeypatch):
    cursor = tmp_path / "seen"
    with monkeypatch.context() as m:
        m.setattr("builtins.print", Mock(side_effect=KeyboardInterrupt))
        with pytest.raises(KeyboardInterrupt):
            cli.main(["--live", "--cursor", str(cursor)])
    assert not cursor.exists()


def test_live_requires_opt_in():
    with pytest.raises(ValueError):
        box.observe()


def test_drift_does_not_advance(api, tmp_path, capsys):
    cursor = tmp_path / "seen"
    api["after"] = {**api["pr"], "head": {"sha": "b" * 40}}
    assert cli.main(["--live", "--cursor", str(cursor)]) == 1
    assert json.loads(capsys.readouterr().out)["error"] == "pr_drift"
    assert not cursor.exists()


@pytest.mark.parametrize(
    "defect", ["none", "missing", "cancelled", "wrong_plan", "old_gate", "extra"]
)
@pytest.mark.parametrize("profile", ["platform", "dev-all", "dev-desktop", "dev-tests", "dev-ui"])
def test_scoped_matrix_with_partial_rerun(api, defect, profile):
    from madk_core.review_inbox.matrix import required

    api["run"]["run_attempt"] = 2
    jobs = api["jobs"]
    template = jobs[0].copy()
    jobs[:] = [dict(template, name=name) for name in required(profile)]
    for job in jobs[-2:]:
        job["run_attempt"] = 2
    if defect == "missing":
        jobs.pop(-2)
    elif defect == "cancelled":
        jobs[-2]["conclusion"] = "cancelled"
    elif defect == "wrong_plan":
        jobs[-1]["name"] = "required (python)"
    elif defect == "old_gate":
        jobs[-1]["run_attempt"] = 1
    elif defect == "extra":
        jobs.append(dict(template, name="browser"))
    report = box.observe(live=True, number=89)
    assert report["items"][0]["green"] is (defect == "none")
    if defect == "none":
        box.classify(report, {})
        validate("report", report)
