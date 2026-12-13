import socket
import subprocess
from unittest.mock import Mock

import pytest

from madk_core import local_launcher as app
from madk_core.local_launcher.__main__ import main


@pytest.fixture
def paths(tmp_path):
    dist = tmp_path / "可信 构建"
    assets = dist / "assets"
    assets.mkdir(parents=True)
    names = ["index-1.js", "index-2.css", "mark-3.svg"]
    for name in names:
        (assets / name).write_bytes(b"test")
    (dist / "index.html").write_text(" ".join(f'src="/assets/{name}"' for name in names))
    return tmp_path / "独立 缓存", dist


def test_missing_build(paths, monkeypatch):
    root, _ = paths
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("network"))
    with pytest.raises(app.LaunchError), app.workbench(root, root, live=True):
        pytest.fail()
    assert not root.exists()


def test_offline_duplicate_revoke(paths, monkeypatch):
    root, dist = paths
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("network"))
    with app.workbench(root, dist) as demo:
        port = demo.port
        with pytest.raises(app.LaunchError), app.workbench(root, dist, live=True):
            pytest.fail()
        demo.grant = Mock(side_effect=AssertionError)
        demo.revoke = Mock()
        commands = iter(["handoff", "revoke", "quit"])
        monkeypatch.setattr("builtins.input", lambda _: next(commands))
        monkeypatch.setattr("sys.stdin.isatty", lambda: False)
        app.console(demo)
        demo.revoke.assert_called_once_with("operator")
        assert not (root / "progress.db").exists()
    with socket.socket() as sock:
        assert sock.connect_ex(("127.0.0.1", port)) != 0


@pytest.mark.parametrize("code", [1, 130])
def test_child_failure(paths, monkeypatch, code):
    root, dist = paths
    root.mkdir()
    original = root / "progress.db"
    original.write_bytes(b"original")
    child = Mock(return_value=subprocess.CompletedProcess([], code))
    monkeypatch.setattr(subprocess, "run", child)
    with (
        pytest.raises(KeyboardInterrupt if code == 130 else app.LaunchError),
        app.workbench(root, dist, live=True),
    ):
        pytest.fail()
    assert "--live" in child.call_args.args[0]
    assert original.read_bytes() == b"original"
    with app.workbench(root, dist):
        pass


def test_interrupt(paths, monkeypatch):
    root, dist = paths
    monkeypatch.setattr("builtins.input", Mock(side_effect=KeyboardInterrupt))
    assert main(["--state-dir", str(root), "--web-dist", str(dist)]) == 130
    with app.workbench(root, dist):
        pass


@pytest.mark.parametrize("cycles,interval", [(4, 120), (0, 120), (2, 119)])
def test_bounds(paths, cycles, interval):
    with (
        pytest.raises(app.LaunchError),
        app.workbench(*paths, live=True, cycles=cycles, interval=interval),
    ):
        pytest.fail()
