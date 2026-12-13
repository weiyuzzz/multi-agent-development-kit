import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from madk_core.counter_recovery import inspect
from madk_core.counter_recovery.__main__ import trial
from madk_core.process_pilot import pilot
from madk_core.session_control import Target


def read(path, *args):
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2] / "src"),
               PYTHONIOENCODING="cp1252")
    return subprocess.check_output(
        [sys.executable, "-m", "madk_core.counter_recovery", "inspect", str(path), *args],
        env=env, encoding="utf-8",
    )


@pytest.mark.parametrize("mode,code,phase", [
    ("before", 41, "prepared"), ("after", 42, "sent"),
    ("unrecorded", 43, "sent"), ("normal", 0, "exited"),
])
def test_fresh_reader(tmp_path, mode, code, phase):
    path = tmp_path / "private.jsonl"
    observed = trial(mode, path)
    assert observed["parent_exit"] == code and observed["pipe_eof"]
    before = path.read_bytes(), path.stat().st_mtime_ns
    output = read(path, "--json")
    assert output == read(path, "--json")
    result = json.loads(output)
    assert result["phase"] == phase
    assert result["status"] == ("确认退出" if mode == "normal" else "未知")
    summary = read(path)
    assert result["status"] in summary
    first = json.loads(before[0].splitlines()[0])
    for value in (str(path), "private", first["command_id"], first["target_digest"]):
        assert value not in output + summary
    assert before == (path.read_bytes(), path.stat().st_mtime_ns)


def test_truncation_and_invalid_exit(tmp_path):
    path = tmp_path / "copy"
    assert inspect(path)["status"] == "未知" and not path.exists()
    trial("normal", path)
    data = path.read_bytes()
    for prefix in (b"", data[:-1], data[:-5], data.splitlines(keepends=True)[0],
                   b"".join(data.splitlines(keepends=True)[:-1]),
                   data.replace(b'"exit_code": 0', b'"exit_code": false'), data + b"junk"):
        path.write_bytes(prefix)
        assert inspect(path)["status"] == "未知"


def test_isolation(tmp_path):
    paths = [tmp_path / name for name in ("a", "b")]
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(trial, ("normal", "normal"), paths))
    a, b = [p.read_bytes().splitlines(keepends=True) for p in paths]
    for key in ("target_digest", "command_id"):
        assert json.loads(a[0])[key] != json.loads(b[0])[key]
    paths[0].write_bytes(b"".join(a[:-1] + b[-1:]))
    assert inspect(paths[0])["status"] == "未知"
    assert inspect(paths[1])["status"] == "确认退出"


def test_direct_eof_control():
    # Only the process owner can check the actual return code after EOF.
    with pilot(Target("demo", "cloud-codex-02", "control", "eof")) as counter:
        counter.child.stdin.close()
        assert counter.child.wait(timeout=5) == 3
    assert not counter.reader.is_alive()
    assert counter.state == "unknown"
