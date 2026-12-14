import json
import os
import sqlite3
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import jsonschema
import pytest

from madk_core import public_progress as source
from madk_core.progress_export.__main__ import main


@pytest.fixture
def paths(tmp_path, monkeypatch):
    cache = tmp_path / "独立 缓存"
    out = tmp_path / "公开 进度.json"
    args = ["--cache-dir", str(cache), "--output", str(out)]
    row = {"number": 1, "title": "中文测试", "updated_at": "2025-01-01T00:00:00Z"}
    monkeypatch.setattr(source, "fetch", lambda: ([row], [dict(row, number=2, head_sha="a" * 40)]))
    return cache, out, args


def test_roundtrip(paths, monkeypatch):
    cache, out, args = paths
    assert main(args) == 1
    assert not cache.exists() and not out.exists()
    with pytest.raises(SystemExit) as error:
        main(args + ["--li"])
    assert error.value.code == 2
    assert main(args + ["--live"]) == 0
    original = out.read_bytes()
    assert "中文测试".encode() in original
    schema = Path(__file__).resolve().parents[2] / "schemas/public-progress/snapshot.schema.json"
    jsonschema.validate(json.loads(original.decode("utf8")), json.loads(schema.read_text("utf8")))
    monkeypatch.setattr(source, "fetch", lambda: pytest.fail("unexpected request"))
    assert main(args + ["--live"]) == 1
    out.write_bytes(b"{}")
    assert main(args + ["--overwrite"]) == 0
    assert out.read_bytes() == original
    assert main(args[:3] + [str(cache / "internal.json")]) == 1


@pytest.mark.parametrize("failure", ["expired", "network", "interrupt", "occupied", "corrupt"])
def test_preserve(paths, monkeypatch, failure):
    cache, out, args = paths
    assert main(args + ["--live"]) == 0
    before = out.read_bytes()
    args.append("--overwrite")

    def fail(*args):
        if failure == "network":
            raise source.Failed("network_error")
        if failure == "interrupt":
            raise KeyboardInterrupt
        raise PermissionError

    if failure == "expired":
        future = source._utc() + timedelta(minutes=6)
        monkeypatch.setattr(source, "_utc", lambda: future)
    elif failure == "network":
        monkeypatch.setattr(source, "fetch", fail)
        args.append("--live")
    elif failure == "interrupt":
        monkeypatch.setattr(os, "fsync", fail)
    elif failure == "corrupt":
        with closing(sqlite3.connect(cache / "progress.db")) as db, db:
            db.execute("UPDATE items SET head_sha='invalid'")
    else:
        monkeypatch.setattr(os, "replace", fail)
    # A Windows sharing violation could otherwise mask an unrelated failure.
    assert main(args) == (130 if failure == "interrupt" else 1)
    assert out.read_bytes() == before
    assert not list(out.parent.glob(".madk-*"))


@pytest.mark.skipif(os.name != "nt", reason="Windows file sharing semantics")
def test_windows_open_destination(paths):
    _, out, args = paths
    assert main(args + ["--live"]) == 0
    before = out.read_bytes()
    with out.open("rb"):
        assert main(args + ["--overwrite"]) == 1
    assert out.read_bytes() == before
    assert not list(out.parent.glob(".madk-*"))
    assert main(args + ["--overwrite"]) == 0


def test_simultaneous_publish(paths, monkeypatch):
    _, out, args = paths
    assert main(args + ["--live"]) == 0
    before = out.read_bytes()
    out.unlink()
    ready = threading.Barrier(2)
    sync = os.fsync

    def together(fd):
        sync(fd)
        ready.wait(timeout=10)

    monkeypatch.setattr(os, "fsync", together)
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(main, [args, args])) == [0, 1]
    assert out.read_bytes() == before
    assert not list(out.parent.glob(".madk-*"))


def test_process_termination_before_publish(paths):
    _, out, args = paths
    assert main(args + ["--live"]) == 0
    before = out.read_bytes()
    script = (
        "import os; from madk_core.progress_export.__main__ import main; "
        "os.fsync = lambda fd: os._exit(99); main()"
    )
    src = Path(__file__).resolve().parents[2] / "src"
    result = subprocess.run(
        [sys.executable, "-c", script, *args, "--overwrite"],
        env={**os.environ, "PYTHONPATH": str(src)},
        check=False,
    )
    assert result.returncode == 99
    assert out.read_bytes() == before
