"""Opt-in real browser test. Run after building web/ with the existing lockfile."""

import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from unittest.mock import patch

from madk_core.public_progress import progress
from madk_core.web_read_api import read_snapshot, serve

ROOT = Path(__file__).resolve().parents[2]


def main():
    with TemporaryDirectory() as directory:
        cache = Path(directory)
        rows = [{"number": 1, "title": "synthetic", "updated_at": "2026-01-01T00:00:00Z"}]
        with patch("madk_core.public_progress.fetch", return_value=(rows, [])):
            expected = progress(cache, live=True)
        with serve(web_dist=ROOT / "web/dist", cache_dir=cache) as demo:
            # Private stdin pipe only. No console handoff, arguments, files or URL secrets.
            data = {"port": demo.port, "grant": demo.grant("operator"), "expected": expected}
            # Four concurrent reads, then one UI refresh. Revoke after reading
            # that snapshot, before the browser can submit its second refresh.

            lock = Lock()
            reads = 0

            def snapshot(path):
                nonlocal reads
                result = read_snapshot(path)
                with lock:
                    reads += 1
                    if reads == 5:
                        demo.revoke("operator")
                return result

            with patch("madk_core.web_read_api.read_snapshot", snapshot):
                subprocess.run(
                    ["node", str(Path(__file__).with_suffix(".mjs"))],
                    env={**os.environ, "DEBUG": "", "PWDEBUG": ""},
                    input=json.dumps(data),
                    text=True,
                    check=True,
                    timeout=60,
                )


if __name__ == "__main__":
    main()
