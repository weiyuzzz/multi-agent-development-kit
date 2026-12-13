"""Explicit live acceptance with an isolated cache and synthetic terminal control."""

import argparse
import os
import socket
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest.mock import patch

from madk_core import local_launcher as app
from madk_core.local_launcher.__main__ import main
from madk_core.web_read_api.progress import read_snapshot


def check(root, browser):
    def receive():
        return browser.stdout.readline().strip()

    def send(value):
        print(value, file=browser.stdin, flush=True)

    ports = []

    def interact(demo, child):
        ports.append(demo.port)
        send(demo.port)
        assert receive() == "loaded"
        assert not read_snapshot(root)["observed_at"]
        print("Chromium ready before first observation", flush=True)
        previous = None
        for _ in range(2):
            deadline = monotonic() + 190
            while True:
                data = read_snapshot(root)
                if data["complete"] and data["observed_at"] != previous:
                    break
                if monotonic() > deadline or child.poll() not in (0, None):
                    raise RuntimeError("monitor stopped or timed out")
                sleep(0.25)
            previous = data["observed_at"]
            demo.pairing.begin()
            send(previous)
            if not demo.pairing.confirm(receive()):
                raise RuntimeError("confirmation failed")
            send("confirmed")
            assert receive() == "ok"
            print("UI matched", previous, data["issue_count"], data["pr_count"], flush=True)
        assert child.wait(timeout=10) == 0

    assert receive() == "ready"
    with patch.object(app, "_interact", interact):
        assert (
            main(
                [
                    "--state-dir",
                    str(root),
                    "--live",
                    "--concurrent",
                    "--cycles",
                    "2",
                    "--browser-session",
                ]
            )
            == 0
        )
    with socket.socket() as sock:
        assert sock.connect_ex(("127.0.0.1", ports[0])) != 0
    print("listener closed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", required=True)
    parser.parse_args()
    with (
        TemporaryDirectory(prefix="并行 验收 ") as folder,
        subprocess.Popen(
            ["node", str(Path(__file__).with_suffix(".mjs"))],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            env={**os.environ, "DEBUG": "", "PWDEBUG": ""},
            stderr=subprocess.DEVNULL,
        ) as browser,
    ):
        try:
            check(Path(folder), browser)
        finally:
            if browser.poll() is None:
                browser.kill()
