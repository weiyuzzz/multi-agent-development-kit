"""One GitHub Issue can span independently verified attempts with different casing."""

import csv
import json
from contextlib import closing

import pytest
from test_usage_ledger import Ledger, sample

from madk_core.usage_ledger.outcomes import analyze

REF = "Owner/Repo#7"
LOWER = REF.lower()


def scope(ref, aid="first"):
    return {("team", aid, "s1", aid): ref}


def reading(aid, t, value, stage="execution"):
    return sample(t, value, assignment_id=aid, counter_id=aid, stage=stage)


def outcome(ref, *attempts):
    return {
        "issue": ref,
        "accepted": True,
        "kind": "feature",
        "forecast_tokens": 90,
        "attempts": [
            {"id": aid, "complete": True, "reads": None, "wait_seconds": None} for aid in attempts
        ],
    }


def review(path, *rows, through=2):
    doc = {
        "version": 1,
        "revision": "b" * 40,
        "through": through,
        "project": "team",
        "outcomes": list(rows),
    }
    return analyze({"team": (path, doc)}, grants={"team": "owner"}, enabled=True)


def two_attempts(tmp_path, first=REF, second=LOWER):
    path = tmp_path / "costs.db"
    with closing(Ledger(path, "team")) as book:
        for ref, aid, amount, stage in (
            (first, "first", 80, "execution"),
            (second, "retry", 20, "rework"),
        ):
            book.ingest(
                [reading(aid, 0, 0, stage), reading(aid, 1, amount, stage)], scope(ref, aid)
            )
    return path


def test_existing_rows_merge_in_reports_and_both_exports_without_rewrite(tmp_path):
    path = two_attempts(tmp_path)
    before = path.read_bytes()
    with closing(Ledger(path, "team")) as book:
        assert [r[0] for r in book.db.execute("SELECT issue FROM increments ORDER BY id")] == [
            REF,
            REF.lower(),
        ]
        assert {r["issue"] for r in book.report(redacted=False)["rows"]} == {REF.lower()}
        book.export(tmp_path / "report.csv")
        book.export(tmp_path / "report.json")
    with (tmp_path / "report.csv").open(encoding="utf8") as file:
        csv_rows = list(csv.DictReader(file))
    for rows in [csv_rows, json.loads((tmp_path / "report.json").read_bytes())["rows"]]:
        assert {r["issue"] for r in rows} == {"issue-1"}
        assert len({r["attempt"] for r in rows}) == 2
        assert sum(int(r["tokens"]) for r in rows) == 100
    assert path.read_bytes() == before


def test_one_result_includes_retry_and_counts_once(tmp_path):
    report = review(two_attempts(tmp_path), outcome(REF.upper(), "first", "retry"))
    assert report["tokens"]["accepted"] == report["total_tokens"] == 100
    item = report["outcomes"][0]
    assert item["rework_ratio"] == 0.2 and item["error_tokens"] == 10
    assert report["estimates"][0]["samples"] == 1


def test_do_not_drop_or_split_retry(tmp_path):
    path = two_attempts(tmp_path)
    with pytest.raises(ValueError):
        review(path, outcome(REF, "first"))
    with pytest.raises(ValueError):
        review(path, outcome(REF, "first"), outcome(REF.lower(), "retry"))


def test_replay_and_increment_after_restart_with_new_spelling(tmp_path):
    path = tmp_path / "restart.db"
    baseline = reading("first", 0, 0)
    with closing(Ledger(path, "team")) as book:
        book.ingest([baseline], scope(REF))
    with closing(Ledger(path, "team")) as book:
        assert book.ingest([baseline], scope(REF.lower())) == {"duplicate": 1}
        with pytest.raises(ValueError):
            book.ingest([dict(baseline, total=1)], scope(REF.lower()))
        book.ingest([reading("first", 1, 80)], scope(REF.lower()))
        book.ingest([reading("first", 2, 100)], scope(REF.upper()))
        book.ingest([reading("first", 3, 110, "review")], scope(REF))
        report = book.report()
        assert report["total_tokens"] == 110 and report["unassigned_tokens"] == 10
        assert [r["tokens"] for r in report["rows"]] == [100, 10]


def test_rechecking_case_does_not_reassign_unverified_or_boundary_tokens(tmp_path):
    with closing(Ledger(tmp_path / "costs.db", "team")) as book:
        book.ingest([reading("first", 0, 0), reading("first", 1, 10)], {})
        book.ingest([reading("first", 2, 20)], scope(REF))
        book.ingest([reading("first", 3, 30)], scope(LOWER))
        book.ingest([reading("first", 4, 40)], scope("owner/repo#8"))
        report = book.report()
        assert report["unassigned_tokens"] == 30
        assert {r["reason"]: r["tokens"] for r in report["rows"]} == {
            "unverified": 10,
            "boundary": 20,
            "attributed": 10,
        }


@pytest.mark.parametrize(
    ("a", "b"),
    [(REF, "owner/other#7"), (REF, "owner/repo#8"), ("opaque", "OPAQUE")],
)
def test_other_repositories_numbers_and_opaque_labels_stay_separate(tmp_path, a, b):
    path = two_attempts(tmp_path, a, b)
    report = review(path, outcome(a, "first"), outcome(b, "retry"))
    assert len(report["outcomes"]) == 2
    with pytest.raises(ValueError):
        review(path, outcome(a, "first", "retry"))


def test_one_retry_cannot_take_nine_outcomes_over_the_estimate_threshold(tmp_path):
    path = two_attempts(tmp_path)
    rows = [outcome(REF, "first", "retry")]
    with closing(Ledger(path, "team")) as book:
        for n in range(8, 16):
            ref, aid = f"owner/repo#{n}", f"aid{n}"
            book.ingest([reading(aid, 0, 0), reading(aid, 1, 50)], scope(ref, aid))
            rows.append(outcome(ref, aid))
    estimates = review(path, *rows, through=10)["estimates"]
    assert len(estimates) == 1
    assert estimates[0]["samples"] == 9 and estimates[0]["interval_tokens"] is None
    with pytest.raises(ValueError):
        review(path, outcome(REF, "first"), outcome(LOWER, "retry"), *rows[1:], through=10)
