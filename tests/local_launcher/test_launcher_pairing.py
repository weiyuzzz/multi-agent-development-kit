import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from madk_core import local_launcher as app
from madk_core.local_launcher.__main__ import main


@pytest.fixture
def paths(tmp_path):
    dist = tmp_path / "dist"
    assets = dist / "assets"
    assets.mkdir(parents=True)
    names = ["index-1.js", "index-2.css", "mark-3.svg"]
    for name in names:
        (assets / name).write_bytes(b"fixture")
    (dist / "index.html").write_text(" ".join(f'src="/assets/{name}"' for name in names))
    return tmp_path / "state", dist


@pytest.mark.parametrize("enabled", [True, False])
def test_entry_and_browser_target(monkeypatch, paths, enabled):
    root, dist = paths
    opened = Mock(return_value=True)
    monkeypatch.setattr(app.webbrowser, "open", opened)
    monkeypatch.setattr("builtins.input", lambda _: "quit")
    monkeypatch.setattr(app.subprocess, "run", lambda *a, **kw: pytest.fail("unexpected sync"))
    assert (
        main(
            ["--state-dir", str(root), "--web-dist", str(dist), "--open"]
            + (["--browser-session"] if enabled else [])
        )
        == 0
    )
    url = opened.call_args.args[0]
    assert url.startswith("http://127.0.0.1:") and url.endswith("/pair") == enabled


def test_redirected_commands(paths):
    root, dist = paths
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "madk_core.local_launcher",
            "--state-dir",
            str(root),
            "--web-dist",
            str(dist),
            "--browser-session",
        ],
        input="pair\nconfirm\n12345678\nhandoff\nquit\n",
        env={
            **os.environ,
            "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src"),
            "PYTHONIOENCODING": "utf-8",
        },
        capture_output=True,
        timeout=10,
        encoding="utf-8",
        check=True,
    )
    assert result.stdout.count("仅允许私人交互终端") == 2
    assert "配对成功" not in result.stdout and "Operator (60s)" not in result.stdout
    assert not result.stderr


def test_untrusted_confirmation_preserves_pending(paths, monkeypatch, capsys):
    with app.workbench(*paths, browser_session=True) as demo:
        demo.pairing.begin()
        claim = demo.pairing.request()
        commands = iter(["confirm", claim["code"], "quit"])
        monkeypatch.setattr("builtins.input", lambda _: next(commands))
        monkeypatch.setattr(app, "_private_terminal", lambda: False)
        app.console(demo)
        assert not demo.pairing.authorized(claim["handle"])
        assert claim["handle"] not in capsys.readouterr().out


def test_confirm_revoke_close(paths, monkeypatch, capsys):
    monkeypatch.setattr(app, "_private_terminal", lambda: True)
    with app.workbench(*paths, browser_session=True) as demo:

        def inputs():
            yield "pair"
            claim = demo.pairing.request()
            yield "confirm"
            yield claim["code"]
            assert demo.pairing.authorized(claim["handle"])
            yield "revoke"
            assert not demo.pairing.authorized(claim["handle"])
            assert claim["handle"] not in capsys.readouterr().out
            yield "quit"

        commands = inputs()
        monkeypatch.setattr("builtins.input", lambda _: next(commands))
        app.console(demo)
    assert not demo.pairing.begin()


def test_pairing_lock_and_live_limits(paths, monkeypatch):
    child = Mock(return_value=subprocess.CompletedProcess([], 0))
    monkeypatch.setattr(app.subprocess, "run", child)
    with (
        pytest.raises(app.LaunchError),
        app.workbench(*paths, browser_session=True, live=True, cycles=4),
    ):
        pytest.fail()
    with app.workbench(*paths, browser_session=True, live=True) as demo:
        assert demo.pairing is not None
        with pytest.raises(app.LaunchError), app.workbench(*paths, live=True):
            pytest.fail()
    child.assert_called_once()
    assert "--browser-session" not in child.call_args.args[0]
