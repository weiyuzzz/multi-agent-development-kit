"""Supervised, no-turn Codex pilot. Operator commands allow only synthetic note labels."""

import json
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import UUID

from madk_core.session_control import REVIEW, Command, Target
from madk_core.session_control.recovery import LocalSession
from madk_core.worker_host.store import identity_key

from .transport import connect

NOTES = {"tests": "Synthetic request: add tests.", "docs": "Synthetic request: add documentation."}
_MARKER = "MADK local no-turn pilot."


class Pilot:
    def __init__(self, server, thread, root, journal):
        self._server = server
        self._thread = thread
        self._root = root
        self._journal = journal
        self._closed = False

    def _require_open(self):
        if self._closed:
            raise RuntimeError("session closed")

    def check(self):
        self._require_open()
        thread = self._server.call("thread/read", {"threadId": self._thread["id"]})["thread"]
        if (
            thread["id"] != self._thread["id"]
            or thread["status"]["type"] != "idle"
            or Path(thread["cwd"]) != self._root / "workspace"
            or thread["path"] != self._thread["path"]
        ):
            raise RuntimeError("thread identity or state changed")

    def _log(self):
        path = Path(self._thread["path"]).resolve()
        if not path.is_relative_to(self._root / "home"):
            raise RuntimeError("unexpected thread storage")
        return path

    def count(self, text):
        path = self._log()
        if not path.exists():
            return 0
        with path.open(encoding="utf-8") as stream:
            return sum(
                item.get("role") == "user"
                and item.get("content") == [{"type": "input_text", "text": text}]
                for line in stream
                for item in [json.loads(line)["payload"]]
            )

    def _append(self, text):
        before = self.count(text)
        self._server.call(
            "thread/inject_items",
            {
                "threadId": self._thread["id"],
                "items": [
                    {
                        "type": "message",
                        "role": "user",
                        "content": [{"type": "input_text", "text": text}],
                    }
                ],
            },
        )
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if self.count(text) == before + 1:
                return
            time.sleep(0.05)
        raise RuntimeError("missing append evidence")

    def issue(self, command: Command, *, leader_online=True):
        self._require_open()
        if (command.action == "append" and command.message not in NOTES) or (
            command.action != "append" and command.message
        ):
            raise ValueError("use only approved synthetic note labels")
        return self._journal.issue(command, leader_online=leader_online)

    def deliver(self, command, *, lose_receipt=False):
        self._require_open()

        def apply():
            self.check()
            if command.action == "append":
                self._append(NOTES[command.message])
            elif command.action not in ("pause", "resume"):
                return "rejected"
            return "confirmed"

        return self._journal.deliver_with(command, apply, lose_receipt=lose_receipt)

    def retry_sync(self, command):
        self._require_open()
        return self._journal.retry_sync(command)

    def reconcile(self, command):
        self._require_open()
        self.check()
        return self._journal.reconcile(command)

    def deny(self, command):
        self._require_open()
        if command.action not in REVIEW:
            raise ValueError("not a review action")
        return self._journal.decide(command, "deny")

    def leader_summary(self, command):
        """Read the local Leader projection only after the channel has synced."""
        state = self.summary(command)
        return state if state["leader"] in ("synced", "known") else None

    def summary(self, command):
        self._require_open()
        record = self._journal.snapshot(command)
        return {key: record[key] for key in ("worker", "leader", "attempts", "session_state")}


@contextmanager
def session(parent: Path, target: Target, *, reopen=False):
    """One private directory per assignment. Never silently start a replacement."""
    root = parent.resolve() / identity_key(target.project_id, target.assignment_id)
    if not reopen:
        root.mkdir(mode=0o700)
        (root / "home").mkdir()
        (root / "workspace").mkdir()
    for path in (root, root / "home", root / "workspace"):
        if not path.is_dir() or path.resolve() != path:
            raise ValueError("invalid pilot directory")
    lock_path = root / "owner.lock"
    if lock_path.is_symlink():
        raise ValueError("invalid lock")
    with closing(sqlite3.connect(lock_path, timeout=0)) as lock:
        lock.execute("BEGIN IMMEDIATE")
        params = {"cwd": str(root / "workspace"), "sandbox": "read-only", "approvalPolicy": "never"}
        if reopen:
            (file,) = root.glob("*.sqlite3")
            if file.is_symlink():
                raise ValueError("invalid binding")
            params["threadId"] = str(UUID(file.stem))
            journal = LocalSession(file, target)
        with connect(root) as server:
            result = server.call("thread/resume" if reopen else "thread/start", params)
            thread = result["thread"]
            key = str(UUID(thread["id"]))
            if (
                key != params.get("threadId", key)
                or result["sandbox"]["type"] != "readOnly"
                or result["approvalPolicy"] != "never"
                or Path(result["cwd"]) != root / "workspace"
            ):
                raise RuntimeError("Codex binding mismatch")
            if not reopen:
                journal = LocalSession.create(root / f"{key}.sqlite3", target)
            pilot = Pilot(server, thread, root, journal)
            pilot.check()
            if not reopen:
                pilot._append(_MARKER)
            if pilot.count(_MARKER) != 1:
                raise RuntimeError("missing pilot marker")
            try:
                yield pilot
            finally:
                pilot._closed = True
