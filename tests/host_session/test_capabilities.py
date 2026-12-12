"""Synthetic help only. No installed CLI, sessions or credentials required."""

import json
import subprocess

import pytest

from madk_core.host_session.capabilities import inspect_capabilities

VERSION = ("--version",)
HELP = {
    VERSION: "codex-cli 0.172.0-alpha.2\n",
    ("exec", "--help"): "Usage: codex exec [OPTIONS] [PROMPT]\n      --json\n",
    ("exec", "resume", "--help"): "Usage: codex exec resume [OPTIONS] [SESSION_ID] [PROMPT]",
    ("queue", "--help"): "Usage: codex queue [OPTIONS] --thread <THREAD> --message <TEXT>",
    ("cloud", "exec", "--help"): "Usage: codex cloud exec [OPTIONS] --env <ENV_ID> [QUERY]",
    ("cloud", "status", "--help"): "Usage: codex cloud status [OPTIONS] <TASK_ID>",
}


def test_only_version_and_leaf_help(monkeypatch):
    calls = []

    def fake_run(argv, **kwargs):
        assert argv[0] == "codex"
        args = tuple(argv[1:])
        calls.append(args)
        assert kwargs["stdin"] == kwargs["stderr"] == subprocess.DEVNULL
        assert kwargs["check"] and kwargs["timeout"] > 0 and not kwargs.get("shell")
        return subprocess.CompletedProcess(argv, 0, HELP[args])

    monkeypatch.setattr(subprocess, "run", fake_run)
    report = inspect_capabilities()
    assert calls == list(HELP)
    assert report["version"] == "0.172.0-alpha.2"
    for surface in ("cloud", "local"):
        for action in ("start", "status", "resume", "append", "pause", "stop"):
            row = report[surface][action]
            supported = action in ("start", "status") or (
                surface == "local" and action in ("resume", "append")
            )
            assert row["environment"] == ("help_present" if supported else "unknown")
            assert row["execution"] == "unverified"
            if not supported:
                assert row["reference"] == "unknown"
    assert report["local"]["status"]["reference"] == "stream_only"
    assert report["local"]["append"]["reference"] == "queue_only"


@pytest.mark.parametrize(
    "value",
    [
        FileNotFoundError(),
        PermissionError(),
        subprocess.TimeoutExpired("probe", 5),
        subprocess.CalledProcessError(1, "probe"),
        "",
        "codex-cli 9.0.0",
        "codex-cli 0.172.0-alpha.2\nextra",
        "other 0.172.0-alpha.2",
    ],
)
def test_unknown_version_stops_probing(value):
    def read(args):
        assert args == VERSION
        if isinstance(value, Exception):
            raise value
        return value

    report = inspect_capabilities(read)
    assert report["version"] == "unknown"
    assert "help_present" not in json.dumps(report)
    assert report["cloud"]["start"]["reference"] == "documented"


def test_partial_help_never_infers_other_operations():
    fixtures = HELP.copy()
    fixtures[("exec", "--help")] = "Usage: codex exec [OPTIONS] [PROMPT]\nsee --json"
    fixtures[("queue", "--help")] = "untrusted-output"
    fixtures[("cloud", "status", "--help")] = HELP[("cloud", "exec", "--help")]

    def read(args):
        if args == ("exec", "resume", "--help"):
            raise subprocess.CalledProcessError(1, args, stderr="untrusted-error")
        return fixtures[args]

    report = inspect_capabilities(read)
    assert report["local"]["start"]["environment"] == "help_present"
    for action in ("status", "append", "resume"):
        assert report["local"][action]["environment"] == "unknown"
    assert report["cloud"]["status"]["environment"] == "unknown"
    assert report["cloud"]["start"]["environment"] == "help_present"
    assert "untrusted" not in json.dumps(report)
