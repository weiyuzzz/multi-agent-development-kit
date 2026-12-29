import csv
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import jsonschema
import pytest

from madk_core.usage_ledger import Ledger, bindings, local_sample
from madk_core.usage_ledger.__main__ import main

BASE = datetime(2026, 1, 1, 23, 59, 55, tzinfo=UTC)
RATES = {"demo": {"input": 10, "cache_read": 1, "cache_write": 5, "output": 20}}
SCOPE = {("team", "try1", "s1", "thread1"): "org/private#1"}


def sample(n, value, **kwargs):
    return {
        "project_id": "team",
        "assignment_id": "try1",
        "session_id": "s1",
        "counter_id": "thread1",
        "model": "demo",
        "epoch": "first",
        "stage": "execution",
        "origin": "receipt",
        "observed_at": (BASE + timedelta(seconds=n)).isoformat(),
        "total": value,
        "components": None,
        **kwargs,
    }


def schema(name, value):
    file = Path(__file__).parents[1] / "schemas/usage-ledger" / (name + "-v1.json")
    jsonschema.validate(value, json.loads(file.read_text()))


@pytest.fixture
def book(tmp_path):
    ledger = Ledger(tmp_path / "private.db", "team")
    yield ledger
    ledger.close()


def test_late_and_duplicate_counters_across_restarts(tmp_path):
    path = tmp_path / "private.db"
    book = Ledger(path, "team")
    items = [sample(i, n) for i, n in [(1, 100), (3, 130), (4, 130), (2, 120), (5, 160)]]
    assert book.ingest(items, SCOPE) == {"increment": 2, "baseline": 1, "unchanged": 1, "late": 1}
    book.close()
    with pytest.raises(ValueError):
        Ledger(path, "other")
    again = Ledger(path, "team")
    assert again.ingest(items, SCOPE) == {"late": 4, "duplicate": 1}
    assert again.ingest([sample(6, 180, origin="hub")], SCOPE) == {"overlap": 1}
    assert again.report()["total_tokens"] == 60
    assert again.report()["unassigned_tokens"] == 0
    assert len(again.report()["rows"]) == 2
    assert len(again.report(offset_minutes=480)["rows"]) == 1
    assert again.ingest([sample(7, 20), sample(8, 200)], SCOPE) == {"needs_new_epoch": 2}
    again.ingest([sample(8, 200, epoch="second"), sample(9, 220, epoch="second")], SCOPE)
    assert again.report()["total_tokens"] == 80
    again.close()


def test_stage_conservation_and_boundary(book):
    rows = [sample(0, 0)]
    for i, stage in enumerate(["execution", "rework", "review", "handoff"]):
        rows.extend(
            [sample(i * 2 + 1, i * 20, stage=stage), sample(i * 2 + 2, (i + 1) * 20, stage=stage)]
        )
    rows.extend([sample(9, 90, assignment_id="next"), sample(10, 100, assignment_id="next")])
    book.ingest(rows, SCOPE)
    report = book.report()
    assert report["total_tokens"] == 100
    assert report["unassigned_tokens"] == 20
    assert [r["tokens"] for r in report["rows"] if r["issue"]] == [20] * 4
    assert {r["reason"] for r in report["rows"]} == {"attributed", "unverified", "boundary"}


def test_components_and_prices_are_separate_and_immutable(book, tmp_path):
    parts = {"input": 70, "cache_read": 20, "cache_write": 10, "output": 30, "reasoning": 20}
    before = sample(0, 0, components=dict.fromkeys(parts, 0))
    after = sample(1, 100, components=parts)
    schema("reading", after)
    schema("prices", RATES)
    book.ingest([before, after], SCOPE)
    assert book.report()["rows"][0]["api_nano_usd"] is None
    book.prices("v1", RATES)
    book.prices("v2", {})
    v1 = book.report("v1")
    assert v1["rows"][0]["api_nano_usd"] == 1070
    assert sum(v1["rows"][0][k] for k in RATES["demo"]) == 100
    assert book.report("v2")["rows"][0]["api_nano_usd"] is None
    with pytest.raises(ValueError):
        book.prices("v1", {})
    assert book.report("v1") == v1
    schema("report", v1)
    for suffix in ["json", "csv"]:
        file = tmp_path / ("out." + suffix)
        book.export(file, "v1")
        with pytest.raises(FileExistsError):
            book.export(file, "v1")
        value = file.read_text()
        for key in ("org/private", "try1", "thread1", "demo", "s1", "@", "\\"):
            assert key not in value
        if suffix == "csv":
            assert next(iter(csv.DictReader(value.splitlines())))["tokens"] == "100"


def test_conflict_and_scope_are_atomic(book):
    for bad in [
        sample(1, 120),
        sample(2, 200, project_id="other"),
        sample(2, False),
        sample(2, 120, model="../private"),
        sample(2, 130, components={}),
    ]:
        with pytest.raises(ValueError):
            book.ingest([sample(0, 0), sample(1, 100), bad], SCOPE)
        assert book.report()["total_tokens"] == 0
    with pytest.raises(ValueError):
        book.report(offset_minutes=999)


def test_real_contract_joins_only_verified_counter_scope(tmp_path, book):
    data = {
        "project_id": "team",
        "revision": "a" * 40,
        "assignments": [
            {
                "assignment_id": "try1",
                "agent_id": "w",
                "issue_ref": "org/private#1",
                "session_id": "s1",
            }
        ],
        "sessions": [{"agent_id": "w", "session_id": "s1", "status": "ended"}],
    }
    file = tmp_path / "links"
    file.write_text(
        json.dumps(
            {
                "version": 1,
                "repository": "org/project",
                "project_id": "team",
                "revision": "a" * 40,
                "links": [
                    {
                        "agent_id": "w",
                        "session_id": "s1",
                        "assignment_id": "try1",
                        "issue_ref": "org/private#1",
                        "thread_id": "thread1",
                        "device_id": "device",
                        "relation": "root",
                        "previous_session_id": None,
                        "observed_at": "2020-01-01T00:00:00Z",
                    }
                ],
            }
        )
    )
    assert bindings(data, "org/project", file) == SCOPE
    with pytest.raises(ValueError):
        bindings(data, "other/project", file)
    book.ingest([sample(1, 0, counter_id="other"), sample(2, 9, counter_id="other")], SCOPE)
    assert book.report()["unassigned_tokens"] == 9


def test_local_observation_and_cli_without_binding(tmp_path):
    def local(n):
        return local_sample(
            {
                "project_id": "team",
                "session_id": "s1",
                "unit": "tokens",
                "source": "local-estimate",
                "observed_at": sample(n, 0)["observed_at"],
                "value": n,
            },
            counter_id="thread1",
            epoch="segment",
            model="demo",
            assignment_id="try1",
            stage="execution",
        )

    source = tmp_path / "samples"
    source.write_text("\n".join(json.dumps(local(n)) for n in (1, 4)))
    args = ["--ledger", str(tmp_path / "usage.db"), "--project", "team"]
    main([*args, "ingest", str(source)])
    out = tmp_path / "report.json"
    main([*args, "report", "--export", str(out)])
    result = json.loads(out.read_text())
    assert result["unassigned_tokens"] == result["total_tokens"] == 3
    assert result["rows"][0]["api_nano_usd"] is None
