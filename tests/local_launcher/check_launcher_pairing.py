"""Opt-in Linux PTY + Chromium exercise of the actual workbench commands."""

import os
import pty
import re
import select
import socket
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from madk_core.public_progress import progress


def run(cache, *, reports=None, change=None):
    master, slave = pty.openpty()

    def prompt(command=None):
        if command:
            os.write(master, command + b"\n")
        buf = b""
        while not buf.endswith(b"> "):
            if not select.select([master], [], [], 10)[0]:
                raise TimeoutError("terminal")
            buf += os.read(master, 4096)
        return buf

    with subprocess.Popen(
        [
            sys.executable,
            "-m",
            "madk_core.local_launcher",
            "--state-dir",
            str(cache),
            "--browser-session",
            *(["--review-dir", str(reports)] if reports else []),
        ],
        stdin=slave,
        stdout=slave,
        stderr=slave,
    ) as app:
        try:
            port = int(re.search(rb"127.0.0.1:(\d+)/pair", prompt())[1])
            with subprocess.Popen(
                [
                    "node",
                    str(
                        Path(__file__).with_name(
                            "check_launcher_reviews.mjs"
                            if reports
                            else "check_launcher_pairing.mjs"
                        )
                    ),
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                env={**os.environ, "DEBUG": "", "PWDEBUG": ""},
            ) as browser:
                try:
                    browser.stdin.write(f"{port}\n".encode())
                    browser.stdin.flush()
                    while True:
                        if not select.select([browser.stdout], [], [], 80)[0]:
                            raise TimeoutError("browser")
                        action = browser.stdout.readline().strip()
                        if action == b"quit":
                            os.write(master, b"quit\n")
                            assert app.wait(timeout=8) == 0
                            break
                        if action in (b"pair", b"revoke"):
                            prompt(action)
                        elif change and action in (b"publish", b"stale", b"damage"):
                            change(action)
                        elif reports and re.fullmatch(rb"review [0-9]{8}", action):
                            output = prompt(b"confirm-reviews\n" + action.split()[1])
                            assert "仅可读取待审报告".encode() in output
                        elif re.fullmatch(rb"[0-9]{8}|bad", action):
                            output = prompt(b"confirm\n" + action)
                            assert ("配对成功".encode() in output) == (action != b"bad")
                        else:
                            raise RuntimeError("unexpected browser step")
                        browser.stdin.write(b"ok\n")
                        browser.stdin.flush()
                    browser.stdin.close()
                    assert browser.wait(timeout=10) == 0
                finally:
                    if browser.poll() is None:
                        browser.kill()
        finally:
            if app.poll() is None:
                app.kill()
            os.close(master)
            os.close(slave)
    with socket.socket() as sock:
        assert sock.connect_ex(("127.0.0.1", port)) != 0


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        cache = Path(directory)
        rows = [{"number": 1, "title": "synthetic", "updated_at": "2026-01-01T00:00:00Z"}]
        with patch("madk_core.public_progress.fetch", return_value=(rows, [])):
            progress(cache, live=True)
        run(cache)
        print(
            "PTY + Chromium pairing, invalid input, rotation, logout, revoke, expiry and shutdown passed"
        )
        subprocess.run(
            [
                sys.executable,
                str(Path(__file__).with_name("check_workbench.py")),
                "--state-dir",
                directory,
                "--test-operator",
            ],
            check=True,
            timeout=60,
        )
