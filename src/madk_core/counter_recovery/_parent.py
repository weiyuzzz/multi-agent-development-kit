"""Private interruption harness, launched in a new temporary directory."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4


def main(mode):
    if mode not in ("before", "after", "unrecorded", "normal"):
        raise ValueError("invalid trial")
    script = Path(__file__).resolve().parents[1] / "process_pilot" / "_counter.py"
    identity = dict(command_id=uuid4().hex, target_digest=hashlib.sha256(
        b"demo/cloud-codex-02/counter/" + uuid4().bytes
    ).hexdigest(), action="stop")
    with open("journal.jsonl", "xb") as journal:
        def record(phase, **evidence):
            row = dict(identity, phase=phase, **evidence)
            journal.write((json.dumps(row) + "\n").encode("utf-8"))
            journal.flush()
            os.fsync(journal.fileno())

        # Inherit the observer's stderr pipe. Its EOF is not a wait result.
        with subprocess.Popen(
            [sys.executable, "-I", "-S", str(script)], env={},
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=sys.stderr,
            text=True, bufsize=0,
        ) as child:
            if child.stdout.readline().split() != ["start", "running", "0"]:
                raise RuntimeError("startup")
            record("prepared")
            if mode == "before":
                os._exit(41)
            child.stdin.write("stop\n")
            child.stdin.flush()
            record("sent")
            if mode == "after":
                os._exit(42)
            reply = child.stdout.readline().split()
            if len(reply) != 3 or reply[:2] != ["stop", "stopping"] or not reply[2].isdigit():
                raise RuntimeError("reply")
            if mode == "unrecorded":
                os._exit(43)
            record("acknowledged", reply="stopping")
            code = child.wait(timeout=5)
            if code != 0:
                raise RuntimeError("exit")
            record("exited", exit_code=code)


if __name__ == "__main__":
    main(sys.argv[1])
