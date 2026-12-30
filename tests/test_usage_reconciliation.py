"""Offline reconciliation at the boundary between D06 and D11."""

import csv
import json
import runpy
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier

import pytest
from test_usage_ledger import SCOPE, Ledger, sample, schema
from test_usage_outcomes import make, review

from madk_core.usage_ledger.__main__ import main as ledger_cli
from madk_core.usage_ledger.outcomes import analyze
from madk_core.usage_ledger.outcomes import main as outcome_cli


@pytest.mark.parametrize("first,other", [("receipt", "hub"), ("hub", "receipt")])
def test_overlapping_source_cannot_relabel_the_same_counter(tmp_path, first, other):
    path = tmp_path / "local.db"
    rows = [sample(i, n, origin=first) for i, n in enumerate((100, 130, 160))]
    extra = [dict(r, origin=other, model="unknown") for r in rows]
    with closing(Ledger(path, "team")) as ledger:
        ledger.ingest(rows, SCOPE)
    with closing(Ledger(path, "team")) as ledger:
        assert ledger.ingest(extra, SCOPE) == {"overlap": 3}
        assert ledger.ingest(extra + rows, SCOPE) == {"late": 2, "duplicate": 1, "overlap": 3}
        report = ledger.report()
        assert report["total_tokens"] == 60 and report["unassigned_tokens"] == 0
        for ext in ("json", "csv"):
            output = tmp_path / ("audit." + ext)
            ledger.export(output)
            data = output.read_text()
            if ext == "json":
                assert json.loads(data) == report
            else:
                assert sum(int(r["tokens"]) for r in csv.DictReader(data.splitlines())) == 60
            assert all(k not in data for k in ("thread1", "org/private", "try1"))


def test_same_source_different_model_rolls_back_whole_batch(tmp_path):
    with closing(Ledger(tmp_path / "book", "team")) as ledger:
        ledger.ingest([sample(0, 10)], SCOPE)
        with pytest.raises(ValueError, match="model"):
            ledger.ingest([sample(1, 50), sample(2, 90, model="another")], SCOPE)
        assert ledger.report()["total_tokens"] == 0
        assert ledger.ingest([sample(1, 20)], SCOPE) == {"increment": 1}


def test_explicit_source_switch_retires_previous_epoch(tmp_path):
    path = tmp_path / "data"
    with closing(Ledger(path, "team")) as ledger:
        ledger.ingest([sample(0, 50), sample(1, 70)], SCOPE)
        switch = [
            sample(i, n, epoch="second", origin="hub", model="unknown")
            for i, n in [(2, 500), (3, 510)]
        ]
        assert ledger.ingest(switch, SCOPE) == {"baseline": 1, "increment": 1}
    with closing(Ledger(path, "team")) as ledger:
        assert ledger.ingest([sample(4, 90)], SCOPE) == {"retired": 1}
        assert ledger.ingest([sample(1, 20, epoch="unseen")], SCOPE) == {"late": 1}
        assert ledger.report()["total_tokens"] == 30


def test_two_writers_choose_one_source_with_independent_labels(tmp_path):
    path = tmp_path / "shared.db"
    with closing(Ledger(path, "team")):
        pass
    barrier = Barrier(2)

    def write(origin):
        with closing(Ledger(path, "team")) as ledger:
            barrier.wait(timeout=15)
            return ledger.ingest(
                [sample(i, n, origin=origin, model=origin) for i, n in [(0, 0), (1, 15)]], SCOPE
            )

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(write, ["receipt", "goal"]))
    assert {"overlap": 2} in results
    with closing(Ledger(path, "team")) as ledger:
        assert ledger.report()["total_tokens"] == 15


def test_legacy_conflicting_streams_block_accounting_without_rewriting(tmp_path, capsys):
    path, doc = make(tmp_path)
    with closing(Ledger(path, "private")) as book:
        with book.db:
            book.db.execute(
                "INSERT INTO tips SELECT ?,stamp,sample FROM tips",
                (json.dumps(["thread0", "first", "unknown"]),),
            )
        with pytest.raises(ValueError, match="model"):
            book.ingest([], {})
        with pytest.raises(ValueError, match="model"):
            book.report()
        with pytest.raises(ValueError, match="model"):
            book.export(tmp_path / "blocked.csv")
        assert not (tmp_path / "blocked.csv").exists()
        assert book.db.execute("SELECT COUNT(*) FROM tips").fetchone()[0] == 2
    evidence = tmp_path / "evidence.json"
    evidence.write_text(json.dumps(doc))
    for cli, args in [
        (ledger_cli, ["--project", "private", "report"]),
        (outcome_cli, ["--enable", "--evidence", str(evidence)]),
    ]:
        with pytest.raises(SystemExit) as error:
            cli(["--ledger", str(path), *args])
        assert error.value.code == 2
        output = capsys.readouterr()
        assert not output.out and "Rebuild" in output.err and "thread0" not in output.err
    for role in ("owner", "summary"):
        with pytest.raises(ValueError, match="model"):
            analyze({"private": (path, doc)}, grants={"private": role}, enabled=True)


@pytest.mark.parametrize(
    "first,second,ratio",
    [
        (["work"], ["work"], 0),
        (["work", "work"], ["work", "work", "work"], 3 / 5),
        (["authority", "work", "retry", "acceptance"], ["retry", "work"], 0),
        (["work"], None, None),
    ],
)
def test_accepted_outcome_counts_work_rereads_within_one_attempt(tmp_path, first, second, ratio):
    path, doc = make(tmp_path)
    outcome = doc["outcomes"][0]
    scope = {("private", "next", "s1", "thread1"): outcome["issue"]}
    with closing(Ledger(path, "private")) as ledger:
        rows = [
            sample(i, n, assignment_id="next", project_id="private", stage="rework")
            for i, n in [(0, 0), (1, 50)]
        ]
        ledger.ingest(rows + [dict(r, origin="hub", model="unknown") for r in rows], scope)
    doc["through"] = 2
    attempts = outcome["attempts"]
    attempts.append(dict(attempts[0], id="next"))
    for attempt, purposes in zip(attempts, (first, second), strict=True):
        attempt["reads"] = (
            None
            if purposes is None
            else [{"artifact": "same-file-version", "purpose": p} for p in purposes]
        )
    schema("outcomes", doc)
    report = review((path, doc))
    assert report["total_tokens"] == report["tokens"]["accepted"] == 150
    assert report["outcomes"][0]["repeat_read_ratio"] == ratio
    assert "same-file-version" not in json.dumps(report)


def test_mixed_replay_preserves_each_project_and_stage():
    script = Path(__file__).resolve().parents[1] / "scripts" / "reconcile_usage_ledger.py"
    result = runpy.run_path(str(script))["reconcile"](groups=2)
    assert result["offline"] and result["events"] == 80
    assert len(result["rows"]) == 10
    for project in ("alpha", "beta"):
        rows = [r for r in result["rows"] if r["project"] == project]
        assert sum(r["expected"] for r in rows) == 264
        assert all(r["first_difference"] == r["replay_difference"] == 0 for r in rows)


def test_legacy_ambiguous_epoch_cannot_choose_latest(tmp_path):
    with closing(Ledger(tmp_path / "book", "team")) as book:
        book.ingest([sample(0, 0)], SCOPE)
        with book.db:
            book.db.execute(
                "INSERT INTO tips SELECT ?,stamp,sample FROM tips",
                (json.dumps(["thread1", "second", "demo"]),),
            )
        with pytest.raises(ValueError, match="Ambiguous"):
            book.ingest([sample(1, 1)], SCOPE)
