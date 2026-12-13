import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from madk_core.session_timeline import timeline

ENV = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2] / "src"))


def cli(path, *args):
    return subprocess.run(
        [sys.executable, "-m", "madk_core.session_timeline", str(path), *args],
        capture_output=True, encoding="utf-8", env=ENV,
    )


@pytest.fixture
def snapshots(tmp_path):
    return [
        json.loads(subprocess.check_output([
            sys.executable, "-m", "madk_core.session_control.recovery_demo",
            str(tmp_path / "demo.db"), step,
        ], env=ENV))
        for step in ("start", "retry", "verify", "resume")
    ]


def save(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    return path


def test_demo(tmp_path, snapshots):
    path = save(tmp_path / "copy", snapshots * 2)
    before = path.read_bytes(), path.stat().st_mtime_ns
    result = cli(path, "--json")
    assert result.returncode == 0
    data = json.loads(result.stdout)
    assert data["count"] == 2 and data["schema_version"] == 1
    pause, resume = data["commands"]
    assert [o["worker"] for o in pause["observations"]] == ["未知", "未知", "已确认"]
    assert resume["channel"] == "leader"
    assert "直达" in cli(path).stdout
    assert before == (path.read_bytes(), path.stat().st_mtime_ns)


def test_filter_and_privacy(tmp_path, snapshots):
    row = snapshots[-1]
    cmd = row["command"]
    cmd.update(message="secret", action="/private/secret", command_id="secret")
    cmd["target"]["agent_id"] = "secret"
    other = json.loads(json.dumps(row))
    other["command"]["target"]["project_id"] = "other"
    other["task_id"] = "host-task"
    path = save(tmp_path / "secret", [row, other])
    assert timeline(path)["count"] == 2
    assert timeline(path, project="demo", task="host-task")["count"] == 0
    assert timeline(path, session="elsewhere")["count"] == 0
    result = cli(path, "--project", "other", "--task", "host-task", "--session", "session", "--json")
    assert json.loads(result.stdout)["count"] == 1
    for output in (result, cli(path)):
        assert "secret" not in output.stdout + output.stderr


def test_anomalies(tmp_path, snapshots):
    first, _, verified, last = snapshots
    conflict = dict(first, command=dict(first["command"], message="secret"))
    rows = [last, first, conflict, dict(verified, attempts=5), dict(verified, online_status="lost")]
    path = save(tmp_path / "copy", rows)
    data = timeline(path)
    assert data["count"] == 2
    assert {"ID 冲突", "发出乱序或同刻", "同步缺口", "同步乱序", "在线状态待核"} <= set(
        data["commands"][0]["issues"]
    )
    assert "待复核" in data["status"]
    assert "secret" not in json.dumps(data)


def test_errors(tmp_path):
    path = tmp_path / "secret"
    for args in ([], ["--secret"]):
        result = cli(path, *args)
        assert result.returncode == 2 and "secret" not in result.stderr
        assert not path.exists()
    path.write_text('{"secret":1,"secret":2}', encoding="utf-8")
    result = cli(path)
    assert result.returncode == 2 and "secret" not in result.stderr


@pytest.mark.parametrize("encoding", ["cp1252", "ascii"])
def test_redirected_utf8(tmp_path, snapshots, encoding):
    path = tmp_path / "copy.jsonl"
    snapshots[0]["command"]["message"] = "私密正文"
    path.write_text(json.dumps(snapshots[0], ensure_ascii=False) + "\n", encoding="utf-8")
    env = dict(ENV, PYTHONIOENCODING=encoding, PYTHONUTF8="0")
    for flags in ([], ["--json"]):
        output = tmp_path / "redirected"
        with output.open("wb") as stream:
            result = subprocess.run(
                [sys.executable, "-m", "madk_core.session_timeline", str(path), *flags],
                stdout=stream, stderr=subprocess.PIPE, env=env,
            )
        assert result.returncode == 0, result.stderr
        text = output.read_bytes().decode("utf-8")
        assert "私密正文" not in text
        assert "待复核" in text
        if flags:
            assert json.loads(text)["commands"][0]["action"] == "暂停"
        else:
            assert "直达 暂停 发出" in text
