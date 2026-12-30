"""A missing test dependency must not consume a new model turn or discard a claim."""

import json
import os
import subprocess
import venv
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_goal_lifecycle import goal_project, server  # noqa: F401
from test_supervised import interrupted, pilot  # noqa: F401
from test_worker import fixture  # noqa: F401

from madk_core.worker_host import runner, supervised


@pytest.fixture(scope="module")
def bare_python(tmp_path_factory):
    folder = tmp_path_factory.mktemp("without-pytest")
    venv.EnvBuilder(with_pip=False).create(folder)
    return str(folder / ("Scripts/python.exe" if os.name == "nt" else "bin/python"))


@pytest.mark.parametrize("fixture", [goal_project()], indirect=True)
@pytest.mark.parametrize("mode", ["manual", "paired", "automatic"])
def test_new_goal_requires_host_pytest(pilot, server, bare_python, mode, monkeypatch):  # noqa: F811
    api, approvals, run = pilot
    assert run("run", "--claim")[0] == 0
    code, rows, err = run("execute", "--codex-goal")
    assert code == 0, err
    folder = Path(rows[0]["workspace"]).parent
    server.reply = json.dumps(
        {"files": [{"path": "tests/test_api.py", "content": "def test_ok(): assert True\n"}]}
    )
    original = supervised.stage
    if mode != "manual":

        def confirmed(adapter, credential, args):
            return original(adapter, credential, args, **{mode: lambda *_: None})

        monkeypatch.setattr(supervised, "stage", confirmed)
    with monkeypatch.context() as patch:
        patch.setattr(runner, "sys", SimpleNamespace(executable=bare_python))
        code, _, err = run("execute", "--codex-goal", "--confirm")
    assert code == 2 and "pytest" in err and "dev" in err and bare_python not in err
    assert not folder.exists() and not server.calls and not api.pulls
    assert approvals == (["execute"] if mode == "manual" else [])
    assert run("run", "--claim")[1][0]["status"] == "already_claimed"
    code, _, err = run("execute", "--codex-goal", "--confirm")
    assert code == 0, err
    assert server.calls.count("turn/start") == 1


def test_delivery_rechecks_without_losing_execution(pilot, bare_python, monkeypatch):  # noqa: F811
    api, approvals, run = pilot
    assert run("run", "--claim")[0] == 0
    code, rows, err = run("execute", "--confirm")
    assert code == 0, err
    folder = Path(rows[-1]["workspace"]).parent
    receipt = folder / "execution.json"
    before = receipt.read_bytes()
    with monkeypatch.context() as patch:
        patch.setattr(runner, "sys", SimpleNamespace(executable=bare_python))
        assert run("deliver")[0] == 0
        code, _, err = run("deliver", "--confirm")
    assert code == 2 and "pytest" in err and "dev" in err
    assert not api.pulls and not (folder / "pytest.log").exists()
    assert receipt.read_bytes() == before
    code, rows, err = run("deliver", "--confirm")
    assert code == 0, err
    assert rows[-1]["delivery"]["report"]["tests_run"][0]["result"] == "1 passed"
    assert len(api.pulls) == 1 and not rows[-1]["lease_released"]
    assert approvals == ["execute", "deliver", "deliver"]


def test_host_probe_ignores_project_and_pythonpath(tmp_path, monkeypatch, bare_python):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    (tmp_path / "pytest.py").write_text("raise RuntimeError('project loaded')")
    monkeypatch.setattr(runner, "sys", SimpleNamespace(executable=bare_python))
    with pytest.raises(runner.Blocked, match="pytest.*dev"):
        runner.check_test_host(["pytest"])


@pytest.mark.parametrize(
    "failure", [OSError("local path"), subprocess.TimeoutExpired("private", 1)]
)
def test_unavailable_interpreter_and_no_probe_for_unittest(monkeypatch, failure):
    def fail(*args, **kwargs):
        assert kwargs["timeout"] > 0
        assert not {"PYTHONPATH", "CODEX_HOME", "GITHUB_TOKEN"}.intersection(kwargs["env"])
        raise failure

    monkeypatch.setattr(subprocess, "run", fail)
    runner.check_test_host(["unittest"])
    with pytest.raises(runner.Blocked, match="pytest") as err:
        runner.check_test_host(["unittest", "pytest"])
    assert "private" not in str(err.value) and "local path" not in str(err.value)


@pytest.mark.parametrize("fixture", [goal_project()], indirect=True)
def test_resume_reuses_thread_if_pytest_disappears(pilot, server, bare_python, monkeypatch):  # noqa: F811
    api, _, run = pilot
    assert run("run", "--claim")[0] == 0
    server.reply = json.dumps(
        {"files": [{"path": "tests/test_api.py", "content": "def test_ok(): assert True\n"}]}
    )
    original = server.call

    def disconnect(method, params):
        result = original(method, params)
        if method == "turn/start":
            raise OSError("interrupted after start")
        return result

    with monkeypatch.context() as patch:
        patch.setattr(server, "call", disconnect)
        assert run("execute", "--codex-goal", "--confirm")[0] == 2
    monkeypatch.setattr(runner, "sys", SimpleNamespace(executable=bare_python))
    code, rows, err = run("execute", "--resume-goal", "--confirm")
    assert code == 0, err
    assert rows[-1]["status"] == "local_changes_ready_for_review"
    assert server.calls.count("thread/resume") == server.calls.count("turn/start") == 1
    assert not api.pulls


def test_recover_receipt_without_pytest(interrupted, bare_python, monkeypatch):  # noqa: F811
    api, _, run, work, opts = interrupted
    monkeypatch.setattr(runner, "sys", SimpleNamespace(executable=bare_python))
    code, _, err = run("recover", "--confirm", *opts)
    assert code == 0, err
    assert (work.parent / "execution.json").exists() and not api.pulls
