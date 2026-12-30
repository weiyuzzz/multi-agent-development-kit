"""Recovery must preserve the original project and its evidence, including on failure."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier

import pytest
from test_usage_ledger import RATES, SCOPE, sample
from test_usage_outcomes import make, review

from madk_core.usage_ledger import Ledger
from madk_core.usage_ledger.__main__ import main


def damage(path, statement):
    with closing(sqlite3.connect(path)) as db:
        with db:
            assert db.execute(statement).rowcount != 0
        # These are application-level inconsistencies, even on a healthy SQLite file.
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
    return path.read_bytes()


def rejected(capsys, path, project, *args):
    with pytest.raises(SystemExit) as err:
        main(["--project", project, "--ledger", str(path), *args])
    assert err.value.code == 2
    output = capsys.readouterr()
    assert not output.out and "private-model" not in output.err and str(path) not in output.err


@pytest.mark.parametrize("sql", ["DELETE FROM scope", "DROP TABLE scope"])
def test_orphaned_ledger_cannot_be_claimed_by_any_project(tmp_path, capsys, sql):
    path, _ = make(tmp_path)
    before = damage(path, sql)
    for project in ["other", "private"]:
        rejected(capsys, path, project, "report")
        with pytest.raises(ValueError):
            Ledger(path, project)
        assert path.read_bytes() == before


@pytest.mark.parametrize("kind", ["absent", "empty", "unrelated"])
def test_report_never_initializes_an_existing_or_missing_database(tmp_path, capsys, kind):
    db = tmp_path / "not a ledger #1.db"
    if kind == "empty":
        db.touch()
    if kind == "unrelated":
        damage(db, "CREATE TABLE notes(body TEXT)")
    before = db.read_bytes() if db.exists() else None
    rejected(capsys, db, "team", "report")
    if before is None:
        assert not db.exists()
    else:
        with pytest.raises(ValueError):
            Ledger(db, "team")
        assert db.read_bytes() == before


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE tips",
        "DROP TABLE prices",
        "DROP TABLE increments",
        "DELETE FROM tips WHERE rowid=(SELECT min(rowid) FROM tips)",
        "DELETE FROM increments WHERE id=1",
        "UPDATE increments SET id=0 WHERE id=1",
        "UPDATE increments SET stamp='2099-01-01' WHERE id=1",
    ],
)
def test_incomplete_projection_stops_replay_export_and_review(tmp_path, capsys, sql):
    path, doc = make(tmp_path, n=2)
    before = damage(path, sql)
    out = tmp_path / "result.json"
    rejected(capsys, path, "private", "report", "--export", str(out))
    assert not out.exists()
    with pytest.raises(ValueError):
        review((path, doc))
    with pytest.raises(ValueError), closing(Ledger(path, "private")) as ledger:
        ledger.ingest([], {})
    assert path.read_bytes() == before


@pytest.mark.parametrize("action", ["report", "ingest", "prices", "export"])
def test_open_handle_rechecks_scope_in_the_operation(tmp_path, action):
    path, _ = make(tmp_path)
    with closing(Ledger(path, "private")) as ledger:
        before = damage(path, "UPDATE scope SET project='other'")
        with pytest.raises(ValueError):
            if action == "ingest":
                ledger.ingest([sample(0, 100, project_id="private")], {})
            elif action == "prices":
                ledger.prices("v1", RATES)
            elif action == "export":
                ledger.export(tmp_path / "out.csv")
            else:
                ledger.report()
        assert not (tmp_path / "out.csv").exists()
    assert path.read_bytes() == before


def test_first_write_race_does_not_share_scope(tmp_path):
    path = tmp_path / "shared.db"
    start = Barrier(2)

    def open_once(project):
        start.wait(timeout=15)
        try:
            with closing(Ledger(path, project)) as ledger:
                return ledger.report()["total_tokens"]
        except ValueError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(open_once, ["one", "two"]))
    assert results.count(0) == results.count(None) == 1
    with closing(Ledger(path, ["one", "two"][results.index(0)])) as book:
        assert book.report()["total_tokens"] == 0


def test_rebuild_in_new_file_preserves_damaged_copy_and_newer_readings(tmp_path):
    old = tmp_path / "old.db"
    readings = [sample(i, n) for i, n in enumerate([100, 130, 130, 160])]
    with closing(Ledger(old, "team")) as book:
        book.ingest(readings, SCOPE)
    before = damage(old, "DELETE FROM increments WHERE id=1")
    rebuilt = tmp_path / "recovered.db"
    with closing(Ledger(rebuilt, "team")) as book:
        book.ingest(readings, SCOPE)
        assert book.report()["total_tokens"] == 60
    with closing(Ledger(rebuilt, "team")) as book:
        assert book.ingest([sample(4, 180)], SCOPE) == {"increment": 1}
        assert book.ingest(readings, SCOPE) == {"late": 4}
        book.export(tmp_path / "out.json")
        assert json.loads((tmp_path / "out.json").read_text())["total_tokens"] == 80
    assert old.read_bytes() == before


def test_schema_creation_and_scope_insert_roll_back_together(tmp_path, monkeypatch):
    path = tmp_path / "interrupted.db"
    connect = sqlite3.connect

    def fail_before_scope(*args, **kwargs):
        db = connect(*args, **kwargs)

        def authorize(action, table, *_):
            if action == sqlite3.SQLITE_INSERT and table == "scope":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        db.set_authorizer(authorize)
        return db

    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, "connect", fail_before_scope)
        with pytest.raises(sqlite3.DatabaseError):
            Ledger(path, "team")
    with closing(connect(path)) as db:
        assert not db.execute("SELECT name FROM sqlite_master").fetchall()
    with pytest.raises(ValueError):
        Ledger(path, "other")


def test_existing_v1_database_and_special_characters_in_path(tmp_path, capsys):
    path = tmp_path / "旧账本 #50%.db"
    with closing(Ledger(path, "team")) as book:
        book.ingest([sample(0, 20), sample(1, 50)], SCOPE)
    before = path.read_bytes()
    main(["--ledger", str(path), "--project", "team", "report"])
    assert json.loads(capsys.readouterr().out)["total_tokens"] == 30
    assert path.read_bytes() == before
    with (
        closing(Ledger(path, "team", read_only=True)) as book,
        pytest.raises(sqlite3.OperationalError),
    ):
        book.prices("v1", RATES)
    assert path.read_bytes() == before
