"""Launch the local sync host without a console on Windows."""

import json
import subprocess
import sys
import time
from tempfile import NamedTemporaryFile

from . import _log
from .store import health


def start(root, *, timeout=15):
    """Only acknowledge readiness from the child launched by this invocation."""
    if sys.platform != "win32":
        _log("invalid_arguments")
        return 2

    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    # Each launch gets a separate stream. A competing owner's heartbeat alone
    # cannot tell us that our child acquired the exclusive writer lock.
    with NamedTemporaryFile(
        dir=root, prefix="host-", suffix=".jsonl", delete=False
    ) as log:
        child = subprocess.Popen(
            [sys.executable, "-m", "madk_core.sync_host", "--state-dir", str(root), "run"],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )

    ready = False
    try:
        deadline = time.monotonic() + timeout
        with open(log.name, "rb") as stream:
            while time.monotonic() < deadline:
                result = child.poll()
                line = stream.readline()
                if line.endswith(b"\n"):
                    code = json.loads(line)["code"]
                    if code != "started":
                        _log(code)
                        return 2 if code == "already_running" else 1
                    state = health(root)
                    if state["phase"] == "running" and child.poll() is None:
                        print(json.dumps(state), flush=True)
                        ready = True
                        return 0
                    break
                if result is not None:
                    break
                stream.seek(0)
                time.sleep(0.05)
        _log("check_state_directory")
        return 1
    finally:
        if not ready and child.poll() is None:
            try:
                child.wait(timeout=1)
            except subprocess.TimeoutExpired:
                child.terminate()
                child.wait(timeout=5)
