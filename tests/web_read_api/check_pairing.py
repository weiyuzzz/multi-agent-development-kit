"""Opt-in Chromium check. The private pipe drives trusted terminal actions only."""

import asyncio
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from madk_core.public_progress import progress
from madk_core.web_read_api import serve


async def check(demo, advance):
    child = await asyncio.create_subprocess_exec(
        "node",
        str(Path(__file__).with_suffix(".mjs")),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        env={**os.environ, "DEBUG": "", "PWDEBUG": ""},
    )
    try:
        reply = demo.port
        while True:
            child.stdin.write(f"{reply}\n".encode())
            await child.stdin.drain()
            line = await child.stdout.readline()
            if not line:
                raise RuntimeError("browser stopped before completion")
            action = json.loads(line)
            if action == "done":
                break
            if action == "begin":
                if not demo.pairing.begin():
                    raise RuntimeError("pairing unavailable")
            elif action == "revoke":
                demo.pairing.revoke()
            elif action == "expire":
                advance()
            else:
                if not demo.pairing.confirm(action):
                    raise RuntimeError("terminal confirmation failed")
            reply = "ok"
        child.stdin.close()
        if await child.wait():
            raise RuntimeError("browser failed")
    finally:
        if child.returncode is None:
            child.kill()
            await child.wait()


async def main():
    now = datetime.now(UTC)

    def advance():
        nonlocal now
        now += timedelta(seconds=60)

    with TemporaryDirectory() as folder:
        cache = Path(folder)
        rows = [{"number": 1, "title": "synthetic", "updated_at": "2026-01-01T00:00:00Z"}]
        with patch("madk_core.public_progress.fetch", return_value=(rows, [])):
            progress(cache, live=True)
        with serve(cache_dir=cache, browser_session=True, clock=lambda: now) as demo:
            await asyncio.wait_for(check(demo, advance), timeout=60)
    print("Chromium pairing, concurrent reads, foreign origin, revoke, expiry and logout passed")


if __name__ == "__main__":
    asyncio.run(main())
