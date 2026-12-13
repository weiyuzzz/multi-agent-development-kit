"""One supervised counter per context. No external command interface."""

import errno
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from queue import Empty, Queue
from tempfile import TemporaryDirectory
from threading import Lock, Thread

from madk_core.session_control import Command, Target


def _read(stream, replies):
    try:
        for line in stream:
            replies.put(line)
    finally:
        replies.put("")


class Counter:
    def __init__(self, target: Target, child, directory):
        self.target = target
        self.directory = directory
        self.child = child
        self.state = "starting"
        self.count = 0
        self._history = {}
        self._lock = Lock()
        self._replies = Queue()
        self.reader = Thread(target=_read, args=(child.stdout, self._replies), daemon=True)
        self.reader.start()

    def _ack(self, action, expected, timeout):
        try:
            line = self._replies.get(timeout=timeout)
        except Empty as exc:
            raise TimeoutError("missing acknowledgement") from exc
        fields = line.split()
        if len(fields) != 3 or fields[:2] != [action, expected]:
            raise RuntimeError("lost or invalid acknowledgement")
        value = int(fields[2])
        if value < self.count or (self.state == "paused" and value != self.count):
            raise RuntimeError("invalid progress")
        if action == "stop":
            if self.child.wait(timeout=timeout) != 0:
                raise RuntimeError("abnormal exit")
            expected = "exited"
        elif self.child.poll() is not None:
            raise RuntimeError("unexpected exit")
        self.state, self.count = expected, value
        return expected, value

    def request(self, command: Command, *, timeout=3):
        with self._lock:
            if command.target != self.target or command.message:
                raise ValueError("wrong target or unexpected payload")
            previous = self._history.get(command.command_id)
            if previous:
                if command != previous[0]:
                    raise ValueError("conflicting command")
                return previous[1]
            if self.state not in ("running", "paused"):
                raise ValueError("inactive counter")
            actions = {"progress": self.state, "stop": "stopping"}
            if self.state == "running":
                actions["pause"] = "paused"
            else:
                actions["resume"] = "running"
            action = command.action
            if action not in actions:
                raise ValueError("invalid transition")
            try:
                if self.child.poll() is not None:
                    raise RuntimeError("unexpected exit")
                self.child.stdin.write(action + "\n")
                self.child.stdin.flush()
                result = self._ack(action, actions[action], timeout)
                self._history[command.command_id] = command, result
                return result
            except BaseException:
                self.state = "unknown"
                raise


@contextmanager
def pilot(target: Target):
    if not isinstance(target, Target):
        raise TypeError("target required")
    script = Path(__file__).with_name("_counter.py").resolve()
    with TemporaryDirectory(prefix="madk-counter-") as directory:
        with subprocess.Popen(
            [sys.executable, "-I", "-S", str(script)],
            cwd=directory, env={}, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, bufsize=0,
        ) as child:
            counter = None
            try:
                counter = Counter(target, child, directory)
                counter._ack("start", "running", 3)
                yield counter
            finally:
                if counter and counter.state != "exited":
                    counter.state = "unknown"
                _cleanup(child, counter)


def _cleanup(child, counter):
    # Closing a disconnected Windows pipe may report EINVAL instead of EPIPE.
    disconnected = child.poll() not in (None, 0)
    close_error = None
    try:
        try:
            child.stdin.close()
        except OSError as exc:
            close_error = exc
    finally:
        try:
            child.wait(timeout=2)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
        if counter:
            counter.reader.join(timeout=1)
            if counter.reader.is_alive():
                raise RuntimeError("counter reader did not exit")
    if close_error and not (
        disconnected and child.stdin.closed
        and close_error.errno in (errno.EPIPE, errno.EINVAL)
    ):
        raise close_error
