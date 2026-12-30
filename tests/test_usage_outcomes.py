import json

import pytest
from test_usage_ledger import Ledger, sample, schema

from madk_core.usage_ledger.outcomes import analyze, main


def make(tmp_path, project="private", n=1):
    path = tmp_path / (project + ".db")
    ledger = Ledger(path, project)
    records = []
    for i in range(n):
        issue = f"team/private#{i}"
        aid = f"private-{i}"
        thread = f"thread{i}"
        values = {"input": 70, "cache_read": 20, "cache_write": 10, "output": 30, "reasoning": 20}
        readings = [
            sample(
                j,
                v,
                assignment_id=aid,
                counter_id=thread,
                project_id=project,
                model="private-model",
                components=values if j else dict.fromkeys(values, 0),
                stage="execution" if i else "rework",
            )
            for j, v in enumerate([0, 100])
        ]
        ledger.ingest(readings, {(project, aid, "s1", thread): issue})
        records.append(
            {
                "issue": issue,
                "kind": "feature",
                "accepted": True,
                "forecast_tokens": 70,
                "attempts": [
                    {
                        "id": aid,
                        "complete": True,
                        "wait_seconds": 4,
                        "reads": [
                            {"artifact": "private-path", "purpose": p}
                            for p in ("authority", "work", "acceptance", "work")
                        ],
                    }
                ],
            }
        )
    ledger.close()
    return path, {
        "version": 1,
        "project": project,
        "through": n,
        "revision": "a" * 40,
        "outcomes": records,
    }


def review(source):
    return analyze({"private": source}, grants={"private": "owner"}, enabled=True)


def test_evidence_conservation_and_privacy(tmp_path, capsys):
    path, doc = make(tmp_path, n=3)
    doc["outcomes"][1]["accepted"] = False
    doc["outcomes"].pop()
    schema("outcomes", doc)
    result = review((path, doc))
    assert result["tokens"] == {"accepted": 100, "pending": 100, "unmapped": 100, "unassigned": 0}
    assert result["total_tokens"] == 300
    item = result["outcomes"][0]
    assert item["rework_ratio"] == 1 and item["cache_read_ratio"] == pytest.approx(20 / 70)
    assert item["repeat_read_ratio"] == 0.5 and item["read_coverage"] == 1
    assert item["error_tokens"] == 30 and result["outcomes"][1]["error_tokens"] is None
    assert item["attempts"][0]["rows"][0]["source"] == "receipt"
    assert "private" not in json.dumps(result)
    file = tmp_path / "evidence.json"
    file.write_text(json.dumps(doc))
    main(["--enable", "--ledger", str(path), "--evidence", str(file)])
    assert json.loads(capsys.readouterr().out) == result


def test_missing_attempt_and_incomplete_data(tmp_path):
    path, doc = make(tmp_path)
    doc["outcomes"][0]["attempts"].append(
        {"id": "missing", "wait_seconds": None, "complete": False, "reads": None}
    )
    item = review((path, doc))["outcomes"][0]
    assert item["wait_coverage"] == item["read_coverage"] == 0.5
    for name in (
        "wait_seconds",
        "cache_read_ratio",
        "repeat_read_ratio",
        "error_tokens",
        "rework_ratio",
    ):
        assert item[name] is None


def test_ten_complete_examples(tmp_path):
    path, doc = make(tmp_path, n=10)
    assert review((path, doc))["estimates"][0]["interval_tokens"] == {
        "p10": 100,
        "median": 100,
        "p90": 100,
    }
    doc["outcomes"][0]["attempts"][0]["complete"] = False
    assert review((path, doc))["estimates"][0]["interval_tokens"] is None


def test_permissions_and_disabling(tmp_path):
    one = make(tmp_path)
    two = make(tmp_path, "other")
    assert analyze(None, grants=None) == {"status": "disabled"}
    with pytest.raises(PermissionError):
        analyze({"private": one}, grants={"private": "worker"}, enabled=True)
    summary = analyze({"private": one}, grants={"private": "summary"}, enabled=True)
    assert "outcomes" not in summary and "estimates" not in summary
    both = {"private": one, "other": two}
    with pytest.raises(PermissionError):
        analyze(both, grants={"private": "owner"}, enabled=True)
    result = analyze(both, grants=dict.fromkeys(both, "owner"), enabled=True)
    assert "outcomes" not in result and result["total_tokens"] == 200


def test_reject_stale_or_duplicate(tmp_path):
    path, doc = make(tmp_path)
    with pytest.raises(ValueError):
        review((path, dict(doc, through=0)))
    doc["outcomes"] *= 2
    with pytest.raises(ValueError):
        review((path, doc))


def test_all_attempts_required_for_named_outcome(tmp_path):
    path, doc = make(tmp_path)
    ledger = Ledger(path, "private")
    ledger.ingest(
        [sample(i, n, project_id="private", assignment_id="retry") for i, n in enumerate([0, 55])],
        {("private", "retry", "s1", "thread1"): "team/private#0"},
    )
    ledger.close()
    doc["through"] = 2
    with pytest.raises(ValueError):
        review((path, doc))
    doc["outcomes"][0]["attempts"].append(
        {"id": "retry", "complete": True, "reads": [], "wait_seconds": 0}
    )
    result = review((path, doc))
    assert result["total_tokens"] == 155
    assert len(result["outcomes"][0]["attempts"]) == 2
    assert result["outcomes"][0]["cache_read_ratio"] is None
    assert result["estimates"] == []


@pytest.mark.parametrize(
    ("field", "extra", "accepted"),
    [
        ("project", '"project": "private", ', True),
        ("accepted", '"accepted": false, ', True),
        ("accepted", r'"accept\u0065d": true, ', False),
        ("complete", '"complete": false, ', True),
        ("purpose", '"purpose": "work", ', True),
    ],
)
@pytest.mark.parametrize("options", [[], ["--summary"]])
def test_cli_rejects_duplicate_fields(tmp_path, capsys, field, extra, accepted, options):
    path, doc = make(tmp_path, n=10)
    doc["outcomes"][0]["accepted"] = accepted
    raw = json.dumps(doc)
    key = f'"{field}":'
    evidence = tmp_path / "evidence.json"
    evidence.write_text(raw.replace(key, extra + key, 1), encoding="utf-8-sig")
    before = path.read_bytes()
    with pytest.raises(SystemExit) as exc:
        main(["--enable", "--ledger", str(path), "--evidence", str(evidence), *options])
    captured = capsys.readouterr()
    assert exc.value.code == 2 and not captured.out
    assert "Check local ledger" in captured.err and "private" not in captured.err
    assert path.read_bytes() == before


def test_cli_disabled_skips_evidence_and_ledger(tmp_path, capsys):
    missing = str(tmp_path / "missing")
    main(["--ledger", missing, "--evidence", missing])
    assert json.loads(capsys.readouterr().out) == {"status": "disabled"}
    assert not list(tmp_path.iterdir())
