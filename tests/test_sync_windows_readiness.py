"""Exercise the Windows launch protocol without requiring a Windows process."""

import json
import subprocess
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from madk_core.sync_host import windows


@pytest.mark.parametrize(
    "code, polls, expected",
    [
        ("already_running", [None, 2], 2),
        ("started", [None, 1, 1], 1),
        ("started", [None, None], 0),
    ],
)
def test_running_state_requires_own_live_child(tmp_path, monkeypatch, code, polls, expected):
    child = Mock()
    child.poll.side_effect = polls

    def spawn(args, **options):
        options["stdout"].write(json.dumps({"code": code}).encode() + b"\n")
        return child

    monkeypatch.setattr(windows, "sys", SimpleNamespace(platform="win32", executable="python"))
    monkeypatch.setattr(
        windows,
        "subprocess",
        SimpleNamespace(Popen=spawn, DEVNULL=subprocess.DEVNULL, CREATE_NO_WINDOW=1),
    )
    monkeypatch.setattr(windows, "health", lambda root: {"phase": "running"})
    assert windows.start(tmp_path) == expected
    child.terminate.assert_not_called()


def test_timeout_reaps_unresponsive_child(tmp_path, monkeypatch):
    child = Mock()
    child.poll.return_value = None
    child.wait.side_effect = [subprocess.TimeoutExpired("python", 1), 0]
    monkeypatch.setattr(windows, "sys", SimpleNamespace(platform="win32", executable="python"))
    monkeypatch.setattr(
        windows,
        "subprocess",
        SimpleNamespace(
            Popen=Mock(return_value=child),
            DEVNULL=subprocess.DEVNULL,
            CREATE_NO_WINDOW=1,
            TimeoutExpired=subprocess.TimeoutExpired,
        ),
    )
    assert windows.start(tmp_path, timeout=0) == 1
    child.terminate.assert_called_once_with()
    assert child.wait.call_args_list == [call(timeout=1), call(timeout=5)]
