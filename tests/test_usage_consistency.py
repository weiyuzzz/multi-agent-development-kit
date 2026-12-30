"""Both usage reports must reject contradictory evidence without publishing any of it."""

import json
from contextlib import closing

import pytest
from test_usage_ledger import RATES, SCOPE, sample
from test_usage_outcomes import make
from test_usage_recovery import damage

from madk_core.usage_ledger import Ledger, LedgerConflict
from madk_core.usage_ledger.__main__ import main
from madk_core.usage_ledger.outcomes import analyze
from madk_core.usage_ledger.outcomes import main as review


@pytest.mark.parametrize(
    "change",
    [
        "quantity=1",
        "quantity=0, components=NULL",
        "quantity=1.5, components=NULL",
        "quantity=101, components=NULL",
        "model='other'",
        "stage='private-marker'",
        "reason='private-marker'",
        "attempt=NULL",
        "issue=NULL",
        "reason='boundary'",
        "components=''",
        "components=json_set(components,'$.reasoning',31)",
        "components=json_set(components,'$.cache_read',900)",
        "components=json_set(components,'$.cache_read',-1,'$.input',61)",
        "components=json_set(components,'$.input',40.0)",
        """components=replace(components,'{','{"input":40,')""",
    ],
)
def test_conflicting_increment_stops_all_reports(tmp_path, change):
    path, doc = make(tmp_path, n=2)
    with closing(Ledger(path, "private", read_only=True)) as ledger:
        before = damage(path, f"UPDATE increments SET {change} WHERE id=2")
        with pytest.raises(LedgerConflict):
            ledger.report(redacted=False)
        for suffix in ("csv", "json"):
            out = tmp_path / ("out." + suffix)
            with pytest.raises(LedgerConflict):
                ledger.export(out)
            assert not out.exists()
    for role in ("owner", "summary"):
        with pytest.raises(LedgerConflict):
            analyze({"private": (path, doc)}, grants={"private": role}, enabled=True)
    assert path.read_bytes() == before


def test_running_sum_cannot_exceed_last_cumulative_reading(tmp_path):
    with closing(Ledger(tmp_path / "team.db", "team")) as ledger:
        ledger.ingest([sample(0, 5), sample(1, 20), sample(2, 50)], SCOPE)
        assert ledger.report()["total_tokens"] == 45
        with ledger.db:
            ledger.db.execute("UPDATE increments SET quantity=21 WHERE id=1")
        with pytest.raises(LedgerConflict):
            ledger.report()


@pytest.mark.parametrize(
    "change",
    [
        "json_set(sample,'$.origin','private-marker')",
        "json_set(sample,'$.total',101)",
        """replace(sample,'{','{"origin":"receipt",')""",
    ],
)
def test_tip_conflict_never_prints_private_values(tmp_path, change, capsys):
    path, doc = make(tmp_path)
    before = damage(path, f"UPDATE tips SET sample={change}")
    file = tmp_path / "evidence.json"
    file.write_text(json.dumps(doc))
    for entry, args in [
        (main, ["--project", "private", "report"]),
        (review, ["--enable", "--evidence", str(file)]),
    ]:
        with pytest.raises(SystemExit) as exc:
            entry(["--ledger", str(path), *args])
        output = capsys.readouterr()
        assert exc.value.code == 2 and not output.out and "Rebuild" in output.err
        assert "private-marker" not in output.err and str(path) not in output.err
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "change",
    [
        "json_set(rates,'$.demo.input',-1)",
        "json_set(rates,'$.demo.output',json('true'))",
        """replace(rates,'{','{"demo":{},')""",
    ],
)
def test_only_selected_price_card_is_required_to_be_valid(tmp_path, change):
    path = tmp_path / "ledger.db"
    with closing(Ledger(path, "team")) as ledger:
        ledger.prices("v1", RATES)
        ledger.prices("v2", RATES)
        before = damage(path, f"UPDATE prices SET rates={change} WHERE version='v2'")
        with pytest.raises(LedgerConflict):
            ledger.report("v2")
        assert ledger.report("v1")["rows"] == ledger.report()["rows"] == []
    assert path.read_bytes() == before


def test_unmapped_rows_cannot_bypass_component_checks(tmp_path):
    path, doc = make(tmp_path)
    doc["outcomes"] = []
    damage(path, "UPDATE increments SET components='null'")
    with pytest.raises(LedgerConflict):
        analyze({"private": (path, doc)}, grants={"private": "summary"}, enabled=True)


def test_invalid_price_identifier_cannot_be_exported(tmp_path):
    with (
        closing(Ledger(tmp_path / "ledger.db", "team")) as ledger,
        pytest.raises(ValueError, match="price version"),
    ):
        ledger.export(tmp_path / "out.json", version="")
    assert not (tmp_path / "out.json").exists()
