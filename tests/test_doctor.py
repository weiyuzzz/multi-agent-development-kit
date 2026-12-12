import json

import pytest

from madk_core import doctor
from madk_core.cli import main
from madk_core.errors import PolicyViolation


def test_offline(monkeypatch, capsys):
    calls = []

    def probe(*args):
        calls.append(args)
        return args[1] != "var", b"http://private:secret@127.0.0.1:7890"

    monkeypatch.setattr(doctor, "_probe", probe)
    monkeypatch.setenv("HTTPS_PROXY", "http://private:secret@localhost")
    assert main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "secret" not in out
    assert json.loads(out)["git_https_proxy"] == "loopback"
    assert json.loads(out)["checks"]["author"]["status"] == "warning"
    assert not any(args[1] in ("ls-remote", "api") for args in calls)


def test_git_proxy_failure_separate_from_gh(monkeypatch, capsys):
    monkeypatch.setattr(doctor, "_probe", lambda *a: (a[1] != "ls-remote", b"secret proxy failure"))
    assert main(["doctor", "--repository", "org/repo"]) == 2
    out = capsys.readouterr().out
    assert "secret" not in out
    checks = json.loads(out)["checks"]
    assert checks["git_remote"]["status"] == "failed"
    assert "proxy" in checks["git_remote"]["hint"]
    assert checks["github_user"]["status"] == "ok"


def test_identity_redaction(monkeypatch, capsys):
    def locked(*args):
        raise PolicyViolation("private message")

    monkeypatch.setattr(doctor, "device_secret", locked)
    monkeypatch.setattr(doctor, "_probe", lambda *_: (True, b""))
    assert main(["doctor", "--device", "agent", "--project-repository", "org/private"]) == 2
    out = capsys.readouterr().out
    assert "private message" not in out
    assert json.loads(out)["checks"]["identity"]["status"] == "failed"


@pytest.mark.parametrize("repo", ["org/..", "org/repo?redirect", "https://host/repo"])
def test_invalid_target(repo):
    with pytest.raises(SystemExit):
        main(["doctor", "--repository", repo])
