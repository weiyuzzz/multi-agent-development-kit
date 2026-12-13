import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from madk_core.assignment_inbox.team import inspect_team
from madk_core.worker_triage import WARNING

ACCOUNT = "zephyrlin72-source"


@pytest.mark.parametrize("encoding", ["ascii", "cp1252"])
@pytest.mark.parametrize("as_json", [False, True])
def test_redirected_triage(tmp_path, encoding, as_json):
    cache = tmp_path / "中文 缓存"
    command = [
        sys.executable,
        "-m",
        "madk_core.worker_triage",
        "--cache-dir",
        str(cache),
        "--account",
        ACCOUNT,
        "--issue",
        "26",
    ]
    if as_json:
        command.append("--json")
    env = dict(
        os.environ,
        PYTHONIOENCODING=encoding,
        PYTHONPATH=str(Path(__file__).resolve().parents[2] / "src"),
    )
    inspect_team(cache, account=ACCOUNT, issue=26, live=True, reader=lambda *_: ([], None))
    for source, code in [("cache", 0), ("unknown", 2)]:
        if source == "unknown":
            (database,) = cache.rglob("inbox.sqlite3")
            database.write_bytes(b"invalid database")
        result = subprocess.run(command, env=env, capture_output=True, check=False, timeout=30)
        assert result.returncode == code, result.stderr
        assert not result.stderr
        text = result.stdout.decode("utf-8")
        assert WARNING in text
        if as_json:
            data = json.loads(text)
            assert data["source"] == source
            assert data["execution_authorized"] is False
        else:
            assert ("状态未知" if code else "本地缓存") in text
