"""Offline regression, also runnable directly on a second Windows Python."""

import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from madk_core.web_read_api.progress import read_snapshot
from madk_core.windows_monitor import _lock

SCRIPT = """
import runpy
from madk_core import public_progress
public_progress.fetch=lambda: ([], [])
runpy.run_module("madk_core.local_launcher.worker",run_name="__main__")
"""


def test_strict_redirect_parent_eof():
    with TemporaryDirectory(prefix="工作台 重定向 ") as directory:
        root = Path(directory)
        env = {
            **os.environ,
            "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src"),
            "PYTHONIOENCODING": "cp1252:strict",
            "PYTHONUTF8": "0",
        }
        with subprocess.Popen(
            [
                sys.executable,
                "-c",
                SCRIPT,
                "start",
                "--state-dir",
                directory,
                "--live",
                "--cycles",
                "2",
            ],
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ) as child:
            try:
                deadline = monotonic() + 15
                while not (snapshot := read_snapshot(root))["complete"]:
                    assert child.poll() is None and monotonic() < deadline
                    sleep(0.05)
                # Allow the first report to reach the redirected stream before EOF.
                sleep(0.25)
                out, err = child.communicate(timeout=10)
                assert child.returncode == 130, (child.returncode, err)
                assert not err
                assert "最后成功时间" in out.decode("utf-8")
            finally:
                if child.poll() is None:
                    child.kill()
        assert read_snapshot(root) == snapshot
        with _lock(root) as free:
            assert free


if __name__ == "__main__":
    test_strict_redirect_parent_eof()
    print(sys.version.split()[0], "redirect + EOF: 130, cache and lock OK")
