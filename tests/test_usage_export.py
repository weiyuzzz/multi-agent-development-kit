"""A partial accounting report must never appear under the requested name."""

import csv
import errno
import json
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier

import pytest
from test_usage_ledger import RATES, SCOPE, sample

from madk_core.usage_ledger import Ledger
from madk_core.usage_ledger.__main__ import main


@pytest.fixture
def ledger(tmp_path):
    path = tmp_path / "local.db"
    with closing(Ledger(path, "team")) as book:
        book.ingest([sample(0, 10), sample(1, 110)], SCOPE)
        book.prices("v1", RATES)
    return path


def check_export(path):
    text = path.read_text(encoding="utf8")
    assert not any(s in text for s in ("org/private", "thread1", "demo", "try1"))
    if path.suffix == ".json":
        report = json.loads(text)
        assert report["total_tokens"] == 100
        assert report["offset_minutes"] == 480
        assert report["price_version"] == "v1"
    else:
        (row,) = csv.DictReader(text.splitlines())
        assert (row["tokens"], row["price_version"], row["offset_minutes"]) == ("100", "v1", "480")


@pytest.mark.parametrize("suffix", [".csv", ".json"])
def test_full_during_export_keeps_name_free_for_retry(ledger, suffix, monkeypatch, capsys):
    target = ledger.with_suffix(suffix)
    original = ledger.read_bytes()
    args = [
        "--ledger",
        str(ledger),
        "--project",
        "team",
        "report",
        "--prices",
        "v1",
        "--offset-minutes",
        "480",
        "--export",
        str(target),
    ]

    def disk_full(*args, **kwargs):
        raise OSError(errno.ENOSPC, "private storage full")

    with monkeypatch.context() as patch:
        if suffix == ".json":

            def partial(report, out, **kwargs):
                out.write('{"rows": [')
                disk_full()

            patch.setattr(json, "dump", partial)
        else:
            # Allow the CSV header to reach the stream, then fail on a data row.
            write = csv.DictWriter.writerow

            def fail_row(writer, row):
                if row["tokens"] != "tokens":
                    disk_full()
                return write(writer, row)

            patch.setattr(csv.DictWriter, "writerow", fail_row)
        with pytest.raises(SystemExit) as err:
            main(args)
    output = capsys.readouterr()
    assert err.value.code == 2 and not output.out
    assert "private storage" not in output.err and str(target) not in output.err
    assert list(ledger.parent.iterdir()) == [ledger]
    main(args)
    assert json.loads(capsys.readouterr().out) == {"exported": True}
    check_export(target)
    assert ledger.read_bytes() == original


@pytest.mark.parametrize("suffix", [".csv", ".json"])
def test_sync_failure_cannot_publish(ledger, suffix, monkeypatch):
    target = ledger.with_suffix(suffix)

    def fail(fd):
        assert os.fstat(fd).st_size > 0
        assert not target.exists()
        (staged,) = ledger.parent.glob(".madk-usage-*.tmp")
        assert staged.stat().st_size == os.fstat(fd).st_size
        if os.name != "nt":
            assert staged.stat().st_mode & 0o077 == 0
        raise OSError(errno.EIO, "sync failed")

    monkeypatch.setattr(os, "fsync", fail)
    with closing(Ledger(ledger, "team")) as book, pytest.raises(OSError, match="sync failed"):
        book.export(target)
    assert list(ledger.parent.iterdir()) == [ledger]


@pytest.mark.parametrize("suffix", [".csv", ".json"])
def test_competing_publishers_never_overwrite(ledger, suffix, monkeypatch):
    target = ledger.with_suffix(suffix)
    ready = Barrier(2, timeout=10)
    synced = []
    sync = os.fsync

    def race(fd):
        sync(fd)
        assert not target.exists()
        synced.append(fd)
        ready.wait()

    def export():
        with closing(Ledger(ledger, "team")) as book:
            try:
                book.export(target, "v1", 480)
            except FileExistsError:
                return False
            return True

    monkeypatch.setattr(os, "fsync", race)
    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(export) for _ in range(2)]
        assert sum(f.result() for f in futures) == 1
    assert len(synced) == 2
    check_export(target)
    assert set(ledger.parent.iterdir()) == {ledger, target}


def test_existing_file_created_during_export_is_preserved(ledger, monkeypatch):
    target = ledger.with_suffix(".csv")

    def other_writer(fd):
        with target.open("xb") as out:
            out.write(b"preserve this existing report")

    monkeypatch.setattr(os, "fsync", other_writer)
    with closing(Ledger(ledger, "team")) as book, pytest.raises(FileExistsError):
        book.export(target)
    assert target.read_bytes() == b"preserve this existing report"
    assert set(ledger.parent.iterdir()) == {ledger, target}


def test_existing_link_target_is_never_truncated(ledger):
    target = ledger.with_suffix(".json")
    target.hardlink_to(ledger)
    before = ledger.read_bytes()
    with closing(Ledger(ledger, "team")) as book, pytest.raises(FileExistsError) as err:
        book.export(target)
    assert err.value.errno == errno.EEXIST
    assert target.samefile(ledger) and target.read_bytes() == before
