"""Explicit two-session proof with no model turns or private credentials."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from madk_core.session_control import Command, Target

from . import NOTES, session


def demo():
    first = Target("pilot", "worker-a", "task-a", "session-a")
    second = Target("pilot", "worker-b", "task-b", "session-b")
    append = Command(first, "one", "direct", "append", "tests")
    pause = Command(first, "two", "direct", "pause")
    resume = Command(first, "three", "leader", "resume")
    other = Command(second, "one", "leader", "append", "docs")
    with TemporaryDirectory() as temp:
        root = Path(temp)
        with session(root, first) as a, session(root, second) as b:
            if a._thread["id"] == b._thread["id"] or a._root == b._root:
                raise RuntimeError("isolation failed")
            a.issue(append, leader_online=False)
            a.deliver(append)
            print(json.dumps(a.summary(append)))
            a.retry_sync(append)
            a.deliver(append)
            print(json.dumps(a.summary(append)))
            a.issue(pause)
            print(json.dumps(a.summary(pause)))
            a.deliver(pause, lose_receipt=True)
            print(json.dumps(a.summary(pause)))
            b.issue(other)
            b.deliver(other)
            counts = [[pilot.count(NOTES[k]) for k in ("tests", "docs")] for pilot in (a, b)]
            if counts != [[1, 0], [0, 1]]:
                raise RuntimeError("unexpected message routing")
            print(json.dumps({"note_counts": counts, "independent_threads": True}))
        with session(root, first, reopen=True) as a:
            a.reconcile(pause)
            print(json.dumps(a.summary(pause)))
            a.issue(resume)
            a.deliver(resume)
            print(json.dumps(a.summary(resume)))
            a.issue(append)
            a.deliver(append)
            if a.count(NOTES["tests"]) != 1:
                raise RuntimeError("replay failed")


if __name__ == "__main__":
    if sys.argv[1:] != ["demo"]:
        sys.exit("Usage: python -m madk_core.codex_session demo")
    try:
        demo()
    except Exception:  # noqa: BLE001 - do not expose raw server messages or paths
        sys.exit("Codex pilot incomplete. Verify CLI support and local permissions.")
