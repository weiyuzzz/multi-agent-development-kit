"""Manual, opt-in Chromium check using only an existing public cache and test identity."""

import argparse
import json
import socket
import subprocess
from pathlib import Path

from madk_core.local_launcher import workbench
from madk_core.web_read_api.progress import read_snapshot

parser = argparse.ArgumentParser()
parser.add_argument("--state-dir", type=Path, required=True)
parser.add_argument("--test-operator", action="store_true", required=True)
args = parser.parse_args()
with workbench(args.state_dir, Path("web/dist")) as demo:
    port = demo.port
    expected = read_snapshot(args.state_dir)
    assert expected["issues"] or expected["pull_requests"]
    with subprocess.Popen(
        ["node", str(Path(__file__).with_suffix(".mjs"))],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    ) as child:
        try:
            payload = {"port": port, "grant": demo.grant("operator"), "expected": expected}
            print(json.dumps(payload), file=child.stdin, flush=True)
            assert child.stdout.readline().strip() == "revoke"
            demo.revoke("operator")
            print("revoked", file=child.stdin, flush=True)
            assert child.stdout.readline().strip() == "passed"
            assert child.wait(timeout=10) == 0
        finally:
            if child.poll() is None:
                child.kill()
with socket.socket() as sock:
    assert sock.connect_ex(("127.0.0.1", port)) != 0
print("Chromium: snapshot 200, search, revoked 403, retained, listener closed")
