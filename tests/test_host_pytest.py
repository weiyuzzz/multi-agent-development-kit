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
    (folder / "pytest.ini").write_text("[pytest]\naddopts = -k unrelated\n")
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
    proof = rows[-1]["delivery"]["report"]["tests_run"][0]
    assert proof["result"] == "1 passed" and proof["command"].endswith(" -c " + os.devnull)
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


def test_parent_filter_cannot_hide_failure_or_change_retry(tmp_path):
    (tmp_path / "pytest.ini").write_text("[pytest]\naddopts = -k first\n")
    work = tmp_path / "job/work"
    work.mkdir(parents=True)
    module = work / "test_example.py"
    module.write_text("def test_first(): pass\ndef test_second(): assert False\n")
    with pytest.raises(runner.Blocked, match="Local process failed"):
        runner.verify(work, ["pytest"], 30)
    log = work.parent / "pytest.log"
    failed = log.read_bytes()
    assert b"1 failed, 1 passed" in failed
    module.write_text("def test_first(): pass\ndef test_second(): pass\n")
    [(command, result)] = runner.verify(work, ["pytest"], 30)
    assert result == "2 passed" and log.read_bytes() == failed
    assert list(work.iterdir()) == [module]
    assert command.endswith(" -c " + os.devnull)
    assert str(tmp_path) not in command


@pytest.mark.parametrize(
    "config", ["pytest.ini", ".pytest.ini", "pyproject.toml", "tox.ini", "setup.cfg"]
)
def test_worker_uses_only_project_pytest_settings_and_fixtures(tmp_path, config):
    work = tmp_path / "job/work"
    cases = work / "cases"
    cases.mkdir(parents=True)
    (tmp_path / "conftest.py").write_text("raise RuntimeError('unexpected parent fixture')\n")
    (tmp_path / "pytest.ini").write_text("[pytest]\naddopts = -k unrelated\n")
    (work / "pyproject.toml").write_text('[project]\nname = "example"\n')
    if config == "pyproject.toml":
        settings = '[tool.pytest.ini_options]\npython_files = ["case_*.py"]\n'
    else:
        section = "tool:pytest" if config == "setup.cfg" else "pytest"
        settings = f"[{section}]\npython_files = case_*.py\n"
    (work / config).write_text(settings)
    (cases / "conftest.py").write_text("import pytest\n@pytest.fixture\ndef answer(): return 42\n")
    (cases / "case_example.py").write_text("def test_nested(answer): assert answer == 42\n")
    [(command, result)] = runner.verify(work, ["pytest"], 30)
    assert result == "1 passed" and command.endswith(" -c " + config)


def test_parent_conftest_does_not_run_without_project_settings(tmp_path):
    (tmp_path / "conftest.py").write_text("raise RuntimeError('unexpected parent fixture')\n")
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    work = tmp_path / "work"
    work.mkdir()
    (work / "test_root.py").write_text(
        "from pathlib import Path\n"
        "def test_root(pytestconfig): assert pytestconfig.rootpath == Path.cwd()\n"
    )
    assert runner.verify(work, ["pytest"], 30)[0][1] == "1 passed"


@pytest.mark.parametrize("config", ["nul", "/dev/null", "pytest.ini", "pyproject.toml"])
def test_original_and_isolated_pytest_receipts(config):
    from madk_core.delivery import _suite

    original = "python -B -m pytest -q -p no:cacheprovider"
    isolated = f"{original} --rootdir=. --confcutdir=. -c {config}"
    assert _suite(original) == _suite(isolated) == "python -m pytest -q"
    for other in (isolated + " -k subset", isolated.replace(" -c ", " -c ../")):
        assert _suite(other) == other


def test_unreadable_project_options_stop_before_tests(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    (work / "pyproject.toml").write_text("[invalid")
    with pytest.raises(runner.Blocked, match="project pytest configuration"):
        runner.verify(work, ["pytest"], 30)
    assert not (tmp_path / "pytest.log").exists()


@pytest.mark.parametrize("modern", [True, False])
def test_pytest_config_precedence_matches_host_support(tmp_path, monkeypatch, modern):
    monkeypatch.setattr(runner.metadata, "version", lambda name: "9.0" if modern else "8.0")
    (tmp_path / "tox.ini").write_text("[pytest]\npython_files = case_*.py\n")
    (tmp_path / "pyproject.toml").write_text('[tool.pytest]\npython_files = ["case_*.py"]\n')
    assert runner._pytest_config(tmp_path) == ("pyproject.toml" if modern else "tox.ini")
    (tmp_path / "pytest.ini").write_text("")
    (tmp_path / "pytest.toml").write_text('[pytest]\npython_files = ["case_*.py"]\n')
    assert runner._pytest_config(tmp_path) == ("pytest.toml" if modern else "pytest.ini")
