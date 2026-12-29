"""Small, bounded stdio client. Never log or forward server messages."""

import json
import os
import shutil
import subprocess
import time
from contextlib import contextmanager
from queue import Empty, Queue
from threading import Thread


class Server:
    def __init__(self, process):
        self.process = process
        self.responses = Queue()
        self.sequence = 0

    def read(self):
        try:
            for line in self.process.stdout:
                self.responses.put(line)
        finally:
            self.responses.put(None)

    def call(self, method, params):
        self.sequence += 1
        self.send({"method": method, "params": params, "id": self.sequence})
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            try:
                line = self.responses.get(timeout=max(0, deadline - time.monotonic()))
            except Empty:
                break
            if line is None:
                break
            message = json.loads(line)
            if "method" in message and "id" in message:
                raise RuntimeError("unexpected server request")
            if message.get("id") == self.sequence:
                if "error" in message or not isinstance(message.get("result"), dict):
                    raise RuntimeError("Codex request rejected")
                return message["result"]
        raise RuntimeError("Codex reply unavailable")

    def send(self, message):
        self.process.stdin.write(json.dumps(message).encode() + b"\n")
        self.process.stdin.flush()


@contextmanager
def connect(root, *, goal_workspace=None):
    binary = shutil.which("codex")
    if not binary:
        raise RuntimeError("Codex CLI unavailable")
    env = {name: os.environ[name] for name in ("PATH", "SYSTEMROOT") if name in os.environ}
    env.update(HOME=str(root), USERPROFILE=str(root), CODEX_HOME=str(root / "home"))
    if goal_workspace is not None:
        # Windows shell caches can otherwise land under a literal
        # %SystemDrive% directory in the read-only Goal workspace.
        for name in ("HOME", "USERPROFILE", "CODEX_HOME", "APPDATA", "LOCALAPPDATA",
                     "TEMP", "TMP", "COMSPEC", "PATHEXT", "WINDIR", "SYSTEMDRIVE"):
            env.pop(name, None)
            if name in os.environ:
                env[name] = os.environ[name]
    with subprocess.Popen(
        [binary, "app-server", "--disable", "hooks", "--listen", "stdio://"],
        cwd=goal_workspace or root / "workspace",
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as process:
        server = Server(process)
        reader = Thread(target=server.read, daemon=True)
        reader.start()
        try:
            server.call(
                "initialize",
                {
                    "clientInfo": {"name": "madk_pilot", "version": "1"},
                    "capabilities": {"experimentalApi": True},
                },
            )
            server.send({"method": "initialized"})
            yield server
        finally:
            # A disconnected pipe must not skip the bounded wait and kill path.
            try:
                process.stdin.close()
            except BrokenPipeError:
                pass
            try:
                process.wait(timeout=4)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            reader.join(timeout=2)
