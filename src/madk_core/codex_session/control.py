"""Supervise one explicitly bound, already loaded local Codex turn."""

import json
import re
import secrets
import socket
import time
from contextlib import contextmanager

from ..session_control import Target

ACTIONS = ("turn_append", "turn_pause", "turn_resume")
_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}")


def _require(condition):
    if not condition:
        raise ValueError("Unverified Codex turn")


def endpoint(port, token):
    """Use only the operator's loopback socket. No proxy or redirected credentials."""
    from websockets.sync.client import connect

    port = int(port)
    _require(0 < port <= 65535 and token and token.isascii() and token.isprintable())

    @contextmanager
    def connection():
        with (
            socket.create_connection(("127.0.0.1", port), timeout=3) as sock,
            connect(
                f"ws://127.0.0.1:{port}",
                sock=sock,
                proxy=None,
                additional_headers={"Authorization": "Bearer " + token},
                open_timeout=3,
                close_timeout=1,
                max_size=8 * 1024 * 1024,
            ) as ws,
        ):

            def call(method, params):
                key = secrets.token_hex(12)
                ws.send(json.dumps({"method": method, "params": params, "id": key}))
                deadline = time.monotonic() + 5
                while True:
                    remaining = deadline - time.monotonic()
                    _require(remaining > 0)
                    reply = json.loads(ws.recv(timeout=remaining))
                    if "method" in reply and "id" not in reply:
                        continue
                    _require(
                        reply.get("id") == key
                        and "error" not in reply
                        and isinstance(reply.get("result"), dict)
                    )
                    return reply["result"]

            call("initialize", {"clientInfo": {"name": "madk_workbench", "version": "1"}})
            ws.send(json.dumps({"method": "initialized"}))
            yield call

    return connection


class TurnControl:
    """Access is serialized by Management. Never discover, wake or replace a thread."""

    def __init__(self, connection, target: Target, thread, turn):
        _require(_ID.fullmatch(thread) and _ID.fullmatch(turn))
        self.connection = connection
        self.target = target
        self.thread = thread
        self.turn = turn
        self.paused = False
        self.uncertain = False
        self.ticket = secrets.token_hex(12)

    def eligible(self, snapshot):
        t = self.target
        if (
            snapshot["project_id"] != t.project_id
            or snapshot["leader"] == t.agent_id
            or self.uncertain
        ):
            return False
        active = [
            r
            for r in snapshot["assignments"]
            if r["agent_id"] == t.agent_id
            and r["status"] == "active"
            and r["lease_status"] != "released"
        ]
        return (
            len(active) == 1
            and active[0]["assignment_id"] == t.assignment_id
            and active[0]["session_id"] is None  # populated on delivery or handoff
            and any(
                w["agent_id"] == t.agent_id and w["membership"] == "enabled"
                for w in snapshot["workers"]
            )
            and any(
                s["session_id"] == t.session_id
                and s["agent_id"] == t.agent_id
                and s["status"] in ("running", "unknown")
                for s in snapshot["sessions"]
            )
        )

    def _read(self, call):
        thread = call("thread/read", {"threadId": self.thread, "includeTurns": True})["thread"]
        _require(
            thread["id"] == self.thread
            and thread["turns"]
            and not thread["status"].get("activeFlags")
        )
        last = thread["turns"][-1]
        return thread["status"]["type"], last["id"], last["status"]

    def _check(self, call):
        expected = (
            ("idle", self.turn, "interrupted")
            if self.paused
            else ("active", self.turn, "inProgress")
        )
        _require(self._read(call) == expected)

    def view(self, snapshot):
        if not self.eligible(snapshot):
            return None
        try:
            with self.connection() as call:
                self._check(call)
        except Exception:  # noqa: BLE001 - a disconnected controller must not hide project data
            return None
        t = self.target
        return {
            "agent": t.agent_id,
            "assignment": t.assignment_id,
            "session": t.session_id,
            "turn": self.turn,
            "ticket": self.ticket,
            "paused": self.paused,
        }

    def accepts(self, snapshot, body):
        action = body["action"]
        if (
            not self.eligible(snapshot)
            or self.paused != (action == "turn_resume")
            or body.get("ticket") != self.ticket
            or body.get("turn") != self.turn
        ):
            return False
        keys = {"revision", "action", "ticket", "turn"}
        if action == "turn_append":
            keys.add("message")
            text = body.get("message")
            if (
                not isinstance(text, str)
                or not text.strip()
                or len(text) > 500
                or not text.isprintable()
            ):
                return False
        return set(body) == keys and action in ACTIONS

    def describe(self):
        t = self.target
        return {
            "agent": t.agent_id,
            "assignment": t.assignment_id,
            "session": t.session_id,
            "thread": self.thread,
        }

    def execute(self, request, allowed):
        action = request["action"]
        _require(
            not self.uncertain
            and request["ticket"] == self.ticket
            and request["turn"] == self.turn
            and action in ACTIONS
            and all(request[k] == v for k, v in self.describe().items())
            and self.paused == (action == "turn_resume")
        )
        with self.connection() as call:
            self._check(call)
            _require(allowed())
            self.uncertain = True
            self.ticket = secrets.token_hex(12)
            if action == "turn_pause":
                call("turn/interrupt", {"threadId": self.thread, "turnId": self.turn})
                deadline = time.monotonic() + 5
                while self._read(call) != ("idle", self.turn, "interrupted"):
                    _require(time.monotonic() < deadline)
                    time.sleep(0.1)
                self.paused = True
                status = "interrupted"
            elif action == "turn_resume":
                result = call(
                    "turn/start",
                    {
                        "threadId": self.thread,
                        "input": [
                            {
                                "type": "text",
                                "text": "继续刚才中断的任务。请先检查当前状态，避免重复执行已完成的操作。",
                            }
                        ],
                    },
                )["turn"]
                new = result["id"]
                _require(
                    _ID.fullmatch(new) and new != self.turn and result["status"] == "inProgress"
                )
                _require(self._read(call) == ("active", new, "inProgress"))
                self.turn = new
                self.paused = False
                status = "started"
            else:
                result = call(
                    "turn/steer",
                    {
                        "threadId": self.thread,
                        "expectedTurnId": self.turn,
                        "input": [{"type": "text", "text": request["message"]}],
                    },
                )
                _require(result.get("turnId") == self.turn)
                status = "accepted"
        self.uncertain = False
        return status, self.turn
