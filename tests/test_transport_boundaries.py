import io
import json
import subprocess
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

import pytest

from madk_core.codex_session import transport


def test_isolated_launch_and_bounded_shutdown(tmp_path, monkeypatch):
    monkeypatch.setenv("UNRELATED_PRIVATE_SETTING", "sentinel")
    process = MagicMock()
    process.stdout = [b'{"id":1,"result":{}}\n']
    process.stdin.close.side_effect = BrokenPipeError
    process.wait.side_effect = [subprocess.TimeoutExpired("codex", 4), 0]
    with (
        patch.object(transport.shutil, "which", return_value="codex"),
        patch.object(transport.subprocess, "Popen") as launch,
    ):
        launch.return_value.__enter__.return_value = process
        with transport.connect(tmp_path):
            options = launch.call_args.kwargs
            env = options["env"]
            assert set(env) <= {"PATH", "SYSTEMROOT", "HOME", "USERPROFILE", "CODEX_HOME"}
            assert env["HOME"] == env["USERPROFILE"] == str(tmp_path)
            assert env["CODEX_HOME"] == str(tmp_path / "home")
            assert options["cwd"] == tmp_path / "workspace"
            assert options["stderr"] == subprocess.DEVNULL
            assert "hooks" in launch.call_args.args[0]
    assert process.wait.call_args_list == [call(timeout=4), call()]
    process.kill.assert_called_once_with()


def test_goal_launch_expands_windows_cache_root_without_inheriting_unrelated_settings(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("SYSTEMDRIVE", "D:")
    monkeypatch.setenv("UNRELATED_PRIVATE_SETTING", "sentinel")
    workspace = tmp_path / "private-copy"
    with (
        patch.object(transport.shutil, "which", return_value="codex"),
        patch.object(transport.subprocess, "Popen") as launch,
    ):
        process = launch.return_value.__enter__.return_value
        process.stdout = [b'{"id":1,"result":{}}\n']
        with transport.connect(tmp_path, goal_workspace=workspace):
            options = launch.call_args.kwargs
            assert options["cwd"] == workspace
            assert options["env"]["SYSTEMDRIVE"] == "D:"
            assert "UNRELATED_PRIVATE_SETTING" not in options["env"]


@pytest.mark.parametrize(
    "reply, reason",
    [
        ({"id": 1, "error": "private detail"}, "Codex request rejected"),
        ({"id": 1, "result": []}, "Codex request rejected"),
        ({"id": 2, "method": "private detail"}, "unexpected server request"),
        ({"id": 2, "result": {}}, "Codex reply unavailable"),
    ],
)
def test_rejects_unsafe_or_unmatched_reply_without_echo(reply, reason):
    server = transport.Server(SimpleNamespace(stdin=io.BytesIO()))
    server.responses.put(json.dumps(reply))
    server.responses.put(None)
    with pytest.raises(RuntimeError) as error:
        server.call("initialize", {})
    assert str(error.value) == reason
