import json
import os
import socket
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import jsonschema
import pytest

from madk_core import public_progress, review_inbox, review_summary, review_watch
from madk_core.review_summary.__main__ import main
from madk_core.web_read_api import reviews

A = "a" * 40
B = "b" * 40
PR_BASE = "https://github.com/weiyuzzz/multi-agent-development-kit/pull/"


def publish(root, rows, age=30, *, historical=False):
    report = {
        "schema_version": "1.0",
        "repository": review_inbox.REPO,
        "source": "live",
        "observed_at": (datetime.now(UTC) - timedelta(seconds=age)).isoformat(),
        "error": None,
        "items": [],
    }
    for n, head in rows.items():
        report["items"].append(
            {
                "pr": n,
                "head": head,
                "draft": False,
                "target": "main",
                "green": not historical,
                "reasons": ["closed"] if historical else [],
                "ci": dict.fromkeys(review_inbox.CELLS, "success"),
            }
        )
    cursor = review_inbox.classify(report, {})
    return root / review_watch._publish(root, report, review_watch._summary(report), cursor)


def cache(root, rows, age=0):
    items = [
        {"number": n, "title": "PRIVATE", "updated_at": "2026-01-01T00:00:00Z", "head_sha": sha}
        for n, sha in rows.items()
    ]
    with (
        patch.object(public_progress, "fetch", return_value=([], items)),
        patch.object(
            public_progress, "_utc", return_value=datetime.now(UTC) - timedelta(seconds=age)
        ),
    ):
        public_progress.progress(root, live=True)


@pytest.fixture
def inputs(tmp_path, monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a: pytest.fail("network"))
    report = tmp_path / "reviews"
    report.mkdir()
    return report, tmp_path / "cache"


def run(inputs, capsys, code=0):
    assert main(["--review-dir", str(inputs[0]), "--cache-dir", str(inputs[1])]) == code
    out, err = capsys.readouterr()
    assert "PRIVATE" not in out + err and str(inputs[0]) not in out + err
    data = json.loads(out)
    schema = Path(__file__).resolve().parents[2] / "schemas/review-summary/summary.json"
    jsonschema.validate(
        data, json.loads(schema.read_text()), format_checker=jsonschema.FormatChecker()
    )
    states = [row["state"] for row in data["items"]]
    lines = err.splitlines()
    total = sum(line.startswith("#") for line in lines)
    assert total == len(states)
    assert lines[2] == (
        f"共 {total} 项，一致 {states.count('same')}，同号 HEAD 变更 {states.count('changed')}，"
        f"新增 {states.count('added')}，不再可见 {states.count('not_visible')}，"
        f"需重查 {states.count('recheck')}"
    )
    assert sum(line.startswith("需重查 · ") for line in lines) == len(data["warnings"])
    return data, err


def test_states_and_read_only(inputs, capsys):
    publish(inputs[0], {1: A, 2: A, 3: B})
    cache(inputs[1], {1: A, 2: B, 4: B})

    def files():
        return {p: p.read_bytes() for root in inputs for p in root.rglob("*") if p.is_file()}

    before = files()
    result, err = run(inputs, capsys)
    assert [r["state"] for r in result["items"]] == ["same", "changed", "not_visible", "added"]
    assert "不再可见" in err and "关闭" not in err
    assert err.count("https://") == 1
    assert next(line for line in err.splitlines() if line.startswith("#2 ")).endswith(PR_BASE + "2")
    assert before == files()


def test_empty_and_missing(inputs, capsys):
    data, err = run(inputs, capsys, 1)
    assert len(data["warnings"]) == 2 and "均为空" not in err
    assert not inputs[1].exists()
    publish(inputs[0], {})
    cache(inputs[1], {})
    data, err = run(inputs, capsys)
    assert not data["items"] and "均为空" in err
    assert "https://" not in err


@pytest.mark.parametrize(
    "fault",
    [
        "repo",
        "cell",
        "partial",
        "cursor",
        "duplicate",
        "stale",
        "cache",
        "older",
        "future",
        "limit",
    ],
)
def test_missing_evidence(inputs, capsys, fault):
    folder = publish(
        inputs[0],
        {n: A for n in range(1, 12 if fault == "limit" else 3)},
        age={"stale": 360, "future": -60}.get(fault, 30),
    )
    cache(inputs[1], {1: A, 2: B}, age={"cache": 360, "older": 90}.get(fault, 0))
    path = folder / "report.json"
    data = json.loads(path.read_text())
    if fault == "repo":
        data["repository"] = "other/repo"
    elif fault == "cell":
        data["items"][0]["ci"].pop(review_inbox.CELLS[0])
    elif fault == "duplicate":
        data["items"].append(data["items"][0])
    elif fault == "cursor":
        (folder / "cursor.json").write_text("{}")
    path.write_text("{" if fault == "partial" else json.dumps(data))
    result, err = run(inputs, capsys, 1)
    assert "需重查 · " in err and result["warnings"]
    assert all(r["state"] == "recheck" for r in result["items"])


@pytest.mark.parametrize("historical", [True, False])
def test_single_report_cannot_establish_batch(inputs, capsys, historical):
    publish(inputs[0], {1: A}, historical=historical)
    cache(inputs[1], {1: A, 2: A})
    data, _ = run(inputs, capsys, 1)
    assert data["items"][1]["state"] == "recheck"
    assert data["items"][0]["state"] == ("recheck" if historical else "same")


def test_report_replaced_after_pointer_read(inputs, monkeypatch, capsys):
    publish(inputs[0], {1: A, 2: A})
    cache(inputs[1], {1: A, 2: A})
    original = reviews._read

    def replace(path, *args):
        data = original(path, *args)
        if path.name == "CURRENT":
            publish(inputs[0], {1: B, 2: B})
        return data

    with monkeypatch.context() as m:
        m.setattr(reviews, "_read", replace)
        data, _ = run(inputs, capsys)
        assert {r["state"] for r in data["items"]} == {"same"}
    data, _ = run(inputs, capsys)
    assert {r["state"] for r in data["items"]} == {"changed"}


def test_cache_replaced_during_comparison(inputs, monkeypatch, capsys):
    publish(inputs[0], {1: A, 2: A})
    cache(inputs[1], {1: A, 2: A})
    original = review_summary.read_reviews

    def replace(*args):
        cache(inputs[1], {1: B, 2: A})
        return original(*args)

    monkeypatch.setattr(review_summary, "read_reviews", replace)
    data, _ = run(inputs, capsys, 1)
    assert "cache_changed" in data["warnings"]
    assert all(row["state"] == "recheck" for row in data["items"])


def test_ambiguous_single_warning_is_not_a_recheck_row(inputs, capsys):
    publish(inputs[0], {1: A})
    cache(inputs[1], {1: A})
    data, err = run(inputs, capsys, 1)
    assert data["warnings"] == ["ambiguous_single"]
    assert "需重查 0" in err
    assert "需重查 · 单项在线报告无法证明覆盖全部开放 PR" in err


@pytest.mark.parametrize("encoding", ["ascii", "cp1252", "utf-16"])
@pytest.mark.parametrize("recheck", [False, True])
def test_review_summary_utf8_pipes(inputs, encoding, recheck):
    report, progress = inputs
    publish(report, {1: A, 2: A, 3: B})
    cache(progress, {1: A, 2: B, 4: B}, age=90 if recheck else 0)
    expected = review_summary.compare(review_dir=report, cache_dir=progress)
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "madk_core.review_summary",
            "--review-dir",
            str(report),
            "--cache-dir",
            str(progress),
        ],
        env={**os.environ, "PYTHONIOENCODING": encoding},
        capture_output=True,
        check=False,
        timeout=30,
    )
    assert proc.returncode == int(recheck)
    assert json.loads(proc.stdout.decode("utf-8")) == expected
    lines = proc.stderr.decode("utf-8").splitlines()
    assert lines == review_summary.summary(expected).splitlines()
    linked = [line for line in lines if "https://" in line]
    numbers = [1, 2, 3, 4] if recheck else [2]
    assert [line.split()[-1] for line in linked] == [PR_BASE + str(n) for n in numbers]
    assert "https://" not in proc.stdout.decode("utf-8")
    assert lines[2] == (
        "共 4 项，一致 0，同号 HEAD 变更 0，新增 0，不再可见 0，需重查 4"
        if recheck
        else "共 4 项，一致 1，同号 HEAD 变更 1，新增 1，不再可见 1，需重查 0"
    )


@pytest.mark.parametrize("number", [True, 0, -1, 2**63, 1.5, "7", "7\nhttps://other.invalid/"])
def test_summary_links_ignore_untrusted_fields(inputs, number):
    publish(inputs[0], {1: A, 2: A})
    cache(inputs[1], {1: B, 2: B})
    result = review_summary.compare(review_dir=inputs[0], cache_dir=inputs[1])
    result["repository"] = "other.invalid/repo"
    result["items"][0]["url"] = "https://other.invalid/pr"
    result["items"][1]["pr"] = number
    text = review_summary.summary(result)
    assert "other.invalid" not in text
    assert text.count("https://") == 1
    assert PR_BASE + "1" in text
