import json
from pathlib import Path

import jsonschema
import pytest
from test_github_adapter import LEADER_CREDENTIAL, PROJECT_REPOSITORY, assignment_packet
from test_outcome_context import install, project
from test_worker import fixture  # noqa: F401
from test_workspace import git

from madk_core import worker
from madk_core.cli import main
from madk_core.worker_host import runner
from madk_core.worker_host import supervised as s


@pytest.fixture
def pilot(fixture, tmp_path, monkeypatch, capsys):  # noqa: F811
    api = fixture.client
    if "outcome_control" not in fixture.load_project_config()["policies"]:
        install(api, project())
    original = api.get_json

    def read(path, *, params=None):
        if path == f"/repos/{PROJECT_REPOSITORY}/commits/HEAD":
            return {"sha": "a" * 40}
        return original(path, params=params)

    monkeypatch.setattr(api, "get_json", read)
    for key in ("GIT_AUTHOR", "GIT_COMMITTER"):
        monkeypatch.setenv(key + "_NAME", "Test")
        monkeypatch.setenv(key + "_EMAIL", "test@example.invalid")
    approvals = []
    monkeypatch.setattr(s, "_approve", approvals.append)

    def model(root, packet, timeout):
        (root / "tests").mkdir()
        (root / "tests/test_api.py").write_text("def test_ok(): assert True\n")

        path = root.parent / "acceptance.json"
        rows = json.loads(path.read_text())
        rows[0]["passes"] = True
        path.write_text(json.dumps(rows))

    monkeypatch.setattr(s, "develop", model)

    def run(action, *options, leader=False):
        args = [
            "leader" if leader else "worker",
            action,
            "--project-repository",
            PROJECT_REPOSITORY,
            "--device",
            "leader-a" if leader else "worker-a",
            "--state-dir",
            str(tmp_path / "state"),
            *options,
        ]
        if action in ("execute", "recover", "deliver"):
            args += ["--assignment-id", assignment_packet()["assignment_id"]]
        code = main(args)
        out, err = capsys.readouterr()
        return code, [json.loads(line) for line in out.splitlines()], err

    return api, approvals, run


def recovered_project():
    from test_leader_outcomes import batch, setup

    cfg, c = setup()
    c["batches"] = [batch(1, kind="failure", bug="repair"), batch(2, kind="fixed", bug="repair")]
    return cfg


@pytest.mark.parametrize("fixture", [recovered_project()], indirect=True)
def test_recovered_outcome_round_trip(pilot, fixture, monkeypatch):  # noqa: F811
    from test_leader_outcomes import A, accept, batch

    from madk_core.control import project_state

    cfg = fixture.load_project_config()
    policies = cfg["policies"]
    assert project_state(policies)["items"][A]["reason"] == "resume"
    test_round_trip(pilot, monkeypatch)
    # Even a successful supervised run and PR do not count as Leader acceptance.
    assert project_state(fixture.load_project_config()["policies"])["accepted"] == 0
    policies["outcome_control"]["batches"].append(batch(3, decisions=[accept(0)]))
    install(fixture.client, cfg)
    view = project_state(fixture.load_project_config()["policies"])
    assert view["percent"] == 60 and not view["items"][A]["resume"]


@pytest.mark.parametrize("fixture", [recovered_project()], indirect=True)
def test_pause_after_recovery_claim_still_blocks_execution(pilot, fixture):  # noqa: F811
    api, _, run = pilot
    assert run("run", "--claim")[1][0]["status"] == "awaiting_confirmation"
    cfg = fixture.load_project_config()
    cfg["policies"]["dispatch"]["paused"] = True
    install(api, cfg)
    assert run("execute", "--confirm")[0] != 0
    assert not api.pulls


def test_round_trip(pilot, monkeypatch):
    api, approvals, run = pilot
    code, rows, err = run("run", "--interactive")
    assert code == 0, (rows, err)
    assert approvals == ["execute", "deliver"]
    assert rows[-1]["delivery"]["delivery_persisted"]
    assert not rows[-1]["lease_released"]
    assert len(api.pulls) == 1
    monkeypatch.setattr(worker, "device_secret", lambda *args: LEADER_CREDENTIAL)
    code, rows, err = run("watch", "--rounds", "1", leader=True)
    assert code == 0, err
    assert len(rows[0]["notifications"]) == 1
    assert not run("watch", "--rounds", "1", leader=True)[1][0]["notifications"]
    assert len(run("review", leader=True)[1][0]["reviews"]) == 1


def test_resume_and_refuse_drift(pilot):
    api, approvals, run = pilot
    assert run("run", "--dry-run")[1][0]["status"] == "would_claim"
    assert run("execute")[0] != 0
    assert run("run", "--claim")[1][0]["status"] == "awaiting_confirmation"
    assert run("run", "--interactive")[1][0]["status"] == "already_claimed"
    assert run("execute")[0] == 0
    assert not approvals
    code, rows, err = run("execute", "--confirm")
    assert code == 0, err
    work = Path(rows[-1]["workspace"])
    assert not (work / ".git").exists()
    schema = Path(__file__).parents[1] / "docs/worker-execution.schema.json"
    jsonschema.validate(
        json.loads((work.parent / "execution.json").read_text()), json.loads(schema.read_text())
    )
    assert run("execute", "--confirm")[0] != 0
    assert run("deliver")[0] == 0
    (work / "tests/test_api.py").write_text("changed")
    assert run("deliver", "--confirm")[0] != 0
    assert not api.pulls and approvals == ["execute"]


def test_incomplete_checklist_then_retry(pilot):
    api, approvals, run = pilot
    assert run("run", "--claim")[0] == 0
    code, rows, err = run("execute", "--confirm")
    assert code == 0, err
    folder = Path(rows[-1]["workspace"]).parent
    path = folder / "acceptance.json"
    checked = path.read_text()
    path.write_text(json.dumps([dict(row, passes=False) for row in json.loads(checked)]))
    assert run("deliver")[0] == 0
    code, _, err = run("deliver", "--confirm")
    assert code == 2 and "acceptance.json" in err
    assert not api.pulls and not (folder / "pytest.log").exists()
    path.write_text(checked)
    assert run("deliver", "--confirm")[0] == 0
    assert approvals == ["execute", "deliver", "deliver"] and len(api.pulls) == 1


def test_retry_delivery_with_existing_logs(pilot):
    api, approvals, run = pilot
    assert run("run", "--claim")[0] == 0
    code, rows, err = run("execute", "--confirm")
    assert code == 0, err
    folder = Path(rows[-1]["workspace"]).parent
    previous = folder / "pytest.log"
    previous.write_text("99 passed")
    code, rows, err = run("deliver", "--confirm")
    assert code == 0, err
    assert rows[-1]["delivery"]["report"]["tests_run"][0]["result"] == "1 passed"
    assert previous.read_text() == "99 passed"
    assert approvals == ["execute", "deliver"] and len(api.pulls) == 1


@pytest.mark.parametrize("files", [("stderr",), ("log", "stderr")])
def test_retry_unittest_preserves_prior_logs(tmp_path, files):
    work = tmp_path / "work"
    work.mkdir()
    for suffix in files:
        (tmp_path / f"unittest.{suffix}").write_text("Ran 9 tests in 1s\n\nOK")
    (work / "test_retry.py").write_text(
        "import unittest\nclass T(unittest.TestCase):\n def test_retry(self): self.fail('new failure')\n"
    )
    with pytest.raises(runner.Blocked, match="Local process failed"):
        runner.verify(work, ["unittest"], 30)
    (fresh,) = tmp_path.glob("verify-*/unittest.stderr")
    assert "AssertionError: new failure" in fresh.read_text()
    for suffix in files:
        assert (tmp_path / f"unittest.{suffix}").read_text() == "Ran 9 tests in 1s\n\nOK"
    assert (tmp_path / "unittest.log").exists() == ("log" in files)


def test_checklist_drift_during_tests_blocks_publication(pilot, monkeypatch):
    api, approvals, run = pilot

    def change_flags(work, tests, timeout):
        path = work.parent / "acceptance.json"
        rows = json.loads(path.read_text())
        rows[0]["passes"] = False
        path.write_text(json.dumps(rows))
        return [("pytest", "passed")]

    monkeypatch.setattr(s, "verify", change_flags)
    assert run("run", "--interactive")[0] != 0
    assert approvals == ["execute", "deliver"] and not api.pulls


def test_reject_unapproved_file(pilot, monkeypatch):
    api, approvals, run = pilot
    monkeypatch.setattr(s, "develop", lambda root, *a: (root / "unrelated").touch())
    assert run("run", "--interactive")[0] != 0
    assert approvals == ["execute"] and not api.pulls


def test_failed_suite_no_publication(pilot, monkeypatch):
    api, approvals, run = pilot

    model = s.develop

    def fail(root, *args):
        model(root, *args)
        (root.parent / "pytest.log").write_text("99 passed")
        (root / "tests/test_api.py").write_text("def test_fail(): assert False\n")

    monkeypatch.setattr(s, "develop", fail)
    code, _, err = run("run", "--interactive")
    assert code == 2 and "Local process failed" in err
    assert approvals == ["execute", "deliver"] and not api.pulls


@pytest.mark.parametrize(
    "path",
    [
        "../x",
        "x/../y",
        "C:/bad",
        "foo\\bar",
        ".git/config",
        "a/.codex/x",
        "a*",
        "NUL.txt",
        "/tmp/test",
    ],
)
def test_bad_scope(path):
    with pytest.raises(runner.Blocked):
        s._safe(path)


def test_unsupported_test():
    with pytest.raises(runner.Blocked):
        runner.profile({"tests": ["pytest -q && echo bad"]}, "main")


@pytest.mark.parametrize("end", ["turn.completed", "turn.failed", "error", "turn.started"])
def test_model_events(tmp_path, monkeypatch, end):
    monkeypatch.setattr(runner, "HOST_WRITES", False)

    def process(argv, root, out, timeout, prompt):
        assert argv[1:6] == ["exec", "--disable", "hooks", "--sandbox", "workspace-write"]
        assert b"Implement a small API endpoint" in prompt and b"Push a branch" not in prompt
        out.write_text(
            "".join(
                json.dumps({"type": kind}) + "\n"
                for kind in ["thread.started", "turn.started", end]
            )
        )

    monkeypatch.setattr(runner.shutil, "which", lambda _: "codex")
    monkeypatch.setattr(runner, "_process", process)
    if end == "turn.completed":
        runner.develop(tmp_path / "work", assignment_packet(), 5)
    else:
        with pytest.raises(runner.Blocked):
            runner.develop(tmp_path / "work", assignment_packet(), 5)


@pytest.mark.parametrize("empty", [True, False])
def test_unittest_profile(tmp_path, empty):
    root = tmp_path / "work"
    root.mkdir()
    if empty:
        with pytest.raises(runner.Blocked):
            runner.verify(root, ["unittest"], 30)
    else:
        (root / "test_x.py").write_text(
            "import unittest\nclass T(unittest.TestCase):\n def test_one(self): pass\n"
        )
        assert runner.verify(root, ["unittest"], 30)[0][1] == "1 passed"


@pytest.mark.parametrize(
    "status,retry", [(0, True), (502, True), (401, False), (403, False), (429, False), (200, False)]
)
def test_preflight_recovery(pilot, monkeypatch, status, retry):
    api, approvals, run = pilot
    original = s._snapshot
    calls = []

    def fail_once(*args):
        calls.append(1)
        if len(calls) == 1:
            raise s.GitHubApiError(
                "private-body",
                status_code=status,
                method="GET",
                path="/repos/private-owner/private-repo/contents/.madk/events/manifest.json?ref=private",
            )
        return original(*args)

    assert run("run", "--claim")[0] == 0
    monkeypatch.setattr(s, "_snapshot", fail_once)
    monkeypatch.setattr(s.time, "sleep", lambda _: None)
    code, rows, err = run("execute")
    assert (code == 0) == retry
    assert len(calls) == (3 if retry else 1)
    assert "GitHub GET events" in err and "private" not in err
    assert not approvals and not api.pulls
    if retry:
        assert rows[0]["action"] == "execute"


def test_interactive_failure_preserves_slot(pilot, monkeypatch):
    api, approvals, run = pilot
    calls = []

    def fail(*args):
        calls.append(1)
        raise s.GitHubApiError("sensitive", status_code=503, method="GET", path="/repos/a/b")

    with monkeypatch.context() as m:
        m.setattr(s, "_business", fail)
        m.setattr(s.time, "sleep", lambda _: None)
        code, rows, err = run("run", "--interactive")
    assert code == 2 and rows[0]["status"] == "awaiting_confirmation"
    assert len(calls) == 3 and not approvals and "HTTP 503" in err and "sensitive" not in err
    assert run("run", "--claim")[1][0]["status"] == "already_claimed"
    assert run("execute")[0] == 0
    assert not api.pulls


def test_never_replay_start(pilot, monkeypatch):
    api, approvals, run = pilot
    calls = []

    def fail(*args):
        calls.append(1)
        raise s.GitHubApiError(
            "secret",
            status_code=502,
            method="PUT",
            path="/repos/a/b/contents/.madk/sessions/secret",
        )

    monkeypatch.setattr(worker, "_start", fail)
    code, _, err = run("run", "--interactive")
    assert code == 2 and len(calls) == 1 and approvals == ["execute"]
    assert "PUT sessions" in err and "secret" not in err and not api.pulls


@pytest.fixture
def interrupted(pilot, monkeypatch):
    api, approvals, run = pilot
    assert run("run", "--claim")[0] == 0
    work = Path(run("execute")[1][0]["workspace"])

    def interrupted_model(root, *args):
        assert root == work
        (work / "tests").mkdir()
        (work / "tests/test_api.py").write_text("def test_ok(): assert True\n")
        (work.parent / "events.stderr").touch()
        (work.parent / "events.jsonl").write_text(
            "".join(
                json.dumps({"type": kind}) + "\n"
                for kind in ("thread.started", "turn.started", "turn.completed")
            )
        )
        raise PermissionError("interrupted before receipt")

    monkeypatch.setattr(s, "develop", interrupted_model)
    assert run("execute", "--confirm")[0] == 2
    assert not (work.parent / "execution.json").exists()
    path = "tests/test_api.py"
    import hashlib

    digest = hashlib.sha256((work / path).read_bytes()).hexdigest()
    return api, approvals, run, work, ("--expect", path, digest)


def test_recover_and_deliver(interrupted):
    api, approvals, run, work, opts = interrupted
    code, rows, err = run("recover")
    assert code == 0, err
    assert rows[0]["changes"] == {opts[1]: opts[2]}
    receipt = work.parent / "execution.json"
    assert not receipt.exists()
    assert run("recover", "--confirm")[0] == 2
    assert run("recover", "--confirm", *opts[:-1], "0" * 64)[0] == 2
    assert run("recover", "--confirm", *opts)[0] == 0
    saved = json.loads(receipt.read_text())
    schema = Path(__file__).parents[1] / "docs/worker-execution.schema.json"
    jsonschema.validate(saved, json.loads(schema.read_text()))
    assert saved["recovery"] == "operator_verified"
    assert not api.pulls and not (work.parent / "pytest.log").exists()
    assert run("recover", "--confirm", *opts)[0] == 2
    assert run("deliver")[1][0]["recovery"] == "operator_verified"
    path = work.parent / "acceptance.json"
    rows = json.loads(path.read_text())
    rows[0]["passes"] = True
    path.write_text(json.dumps(rows))
    assert run("deliver", "--confirm")[0] == 0
    assert approvals == ["execute", "recover", "deliver"] and len(api.pulls) == 1


@pytest.mark.parametrize(
    "fault", ["event", "tests", "pr", "session", "packet", "extra", "drift", "after"]
)
def test_recovery_refuses_conflicts(interrupted, monkeypatch, fault):
    api, _approvals, run, work, opts = interrupted
    folder = work.parent
    events = folder / "events.jsonl"
    if fault == "event":
        events.write_text('{"type":"turn.failed"}\n')
    elif fault == "tests":
        (folder / "unittest.log").touch()
    elif fault == "pr":
        api.pulls.append({})
    elif fault == "session":
        del api.files[
            PROJECT_REPOSITORY,
            ".madk/sessions/"
            + json.loads((folder / "context.json").read_text())["session"]
            + ".json",
        ]
    elif fault == "packet":
        (folder / "packet.json").write_text("{}")
    elif fault == "extra":
        (work / "oops").touch()
    elif fault == "drift":
        monkeypatch.setattr(s, "_approve", lambda action: (work / opts[1]).write_text("different"))
    else:
        assert run("recover", "--confirm", *opts)[0] == 0
        events.write_text(events.read_text() + '{"type":"item.completed"}\n')
        assert run("deliver", "--confirm")[0] == 2
        assert not api.pulls
        return
    assert run("recover", "--confirm", *opts)[0] == 2
    assert not (folder / "execution.json").exists()

def test_context_prompt_and_measured_usage(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "HOST_WRITES", False)
    monkeypatch.setattr(runner.shutil, "which", lambda _: "codex")
    work = tmp_path / "work"
    work.mkdir()
    packet = dict(assignment_packet(), read_first=["guide.md"], context_budget=500)

    def process(argv, root, out, timeout, prompt):
        assert b"guide.md" in prompt and b'"context_budget": 500' in prompt
        out.write_text('{"type":"thread.started"}\n{"type":"turn.started"}\n'
                       '{"type":"turn.completed","usage":{"input_tokens":20,"output_tokens":5}}\n')

    monkeypatch.setattr(runner, "_process", process)
    with pytest.raises(runner.Blocked, match="read_first"):
        runner.develop(work, packet, 5)
    (work / "guide.md").write_text("guide")
    runner.develop(work, packet, 5)
    usage = {}
    runner.validate_turn(tmp_path / "events.jsonl", usage=usage)
    assert usage == {"tokens": 25}
    assert s._usage(tmp_path, packet) == usage
    assert "Compact" in s._usage(tmp_path, dict(packet, context_budget=24))["notice"]
    assert s._usage(work, packet) == {}


def test_smoke_failure_blocks_development_and_can_retry(pilot, monkeypatch, tmp_path):
    api, approvals, run = pilot
    config = project()
    entry = config["repositories"][0]
    marker = tmp_path / "ran"
    command = ["python", "-c", f"from pathlib import Path; Path({str(marker)!r}).touch(); exit(1)"]
    entry["smoke_command"] = command
    install(api, config)
    monkeypatch.setattr(s, "develop", lambda *args: pytest.fail("development started"))
    assert run("run", "--claim")[0] == 0
    assert run("execute")[1][0]["smoke_command"] == command
    assert not marker.exists()
    code, rows, err = run("execute", "--confirm")
    assert code and marker.exists() and "Smoke failed" in err + str(rows)
    assert approvals == ["execute"] and not api.pulls
    assert not list(Path.home().rglob("context.json"))
    assert run("execute")[0] == 0


def test_smoke_uses_default_branch_in_disposable_checkout(pilot, tmp_path, capsys):
    from test_worker import sha, start

    api, _, _ = pilot
    initial = tmp_path / "initial"
    (initial / "baseline").touch()
    git(initial, "add", "baseline")
    git(initial, "commit", "-m", "main only")
    git(initial, "push", str(api.remote), "HEAD:refs/heads/main")
    config = project()
    config["repositories"][0]["smoke_command"] = [
        "python", "-c", "from pathlib import Path; Path('baseline').read_bytes(); Path('output').touch()",
    ]
    install(api, config)
    assert main(start("a")) == 0
    result = json.loads(capsys.readouterr().out)
    root = Path(result["workspace"])
    assert result["smoke"] == {
        "status": "passed", "branch": "main", "commit": sha(initial)
    }
    assert result["smoke"]["commit"] != result["head"]
    assert not (root / "baseline").exists() and not (root / "output").exists()


@pytest.mark.parametrize("value", [[], "python -m pytest", [" "], ["python", 1], ["bad\narg"]])
def test_smoke_argv_schema_and_runtime_agree(value):
    from madk_core.config import validate_project_config

    config = project()
    entry = config["repositories"][0]
    schema = Path(__file__).parents[1] / "schemas/project.schema.json"
    validate = jsonschema.Draft202012Validator(json.loads(schema.read_text()))
    validate.validate(config)
    entry["smoke_command"] = value
    assert any("smoke_command" in e for e in validate_project_config(config))
    assert not validate.is_valid(config)


def test_smoke_config_missing_or_changed_blocks_start(pilot, monkeypatch):
    api, _, run = pilot
    config = project()
    entry = config["repositories"][0]
    original = entry.pop("smoke_command")
    install(api, config)
    monkeypatch.setattr(worker, "_smoke", lambda *a: pytest.fail("ran unapproved command"))
    assert run("run", "--claim")[0] == 0
    code, _, err = run("execute")
    assert code and "smoke_command" in err
    entry["smoke_command"] = original
    install(api, config)

    def change_after_preview(action):
        entry["smoke_command"] = ["python", "other.py"]
        install(api, config)

    monkeypatch.setattr(s, "_approve", change_after_preview)
    code, _, err = run("execute", "--confirm")
    assert code and "Smoke command changed" in err
