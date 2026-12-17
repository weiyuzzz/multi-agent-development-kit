"""Local observation only. No Worker, prompts, network listener or assignments."""

import argparse
import json
import os
import re
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Timer

from ..local_usage import _session_file

EVENT = re.compile(
    rb'^\{"timestamp":"([^"]+)",(?:"ordinal":\d+,)?"type":"event_msg","payload":\{"type":"(task_started|task_complete|turn_aborted|item_completed|token_count)"'
)
STATES = {"task_started": "active", "task_complete": "completed", "turn_aborted": "aborted"}


def execution(path, now):
    if not path:
        return "unknown"
    _session_file(path)
    state = "unknown"
    last = 0
    with path.open("rb") as stream:
        size = stream.seek(0, 2)
        start = max(0, size - 16 * 1024 * 1024)
        stream.seek(start)
        if start:
            stream.readline(size - start)
        while stream.tell() < size:
            line = stream.readline(size - stream.tell())
            match = EVENT.match(line[:256])
            if not match or not line.endswith(b"\n"):
                continue
            stamp = datetime.fromisoformat(match[1].decode())
            if stamp.tzinfo is None or stamp.timestamp() > now:
                return "unknown"
            last = stamp.timestamp()
            state = STATES.get(match[2].decode(), state)
    return "unknown" if state == "active" and now - last > 120 else state


def selected():
    key = os.getenv("CODEX_THREAD_ID", "")
    if not re.fullmatch("[0-9a-f-]{36}", key):
        return None
    root = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "sessions"
    matches = list(root.glob(f"????/??/??/rollout-*-{key}.jsonl"))
    return matches[0] if len(matches) == 1 else None


def windows(result):
    group = (result.get("rateLimitsByLimitId") or {}).get("codex")
    if not group:
        group = result.get("rateLimits") or {}
        if group.get("limitId") != "codex":
            return {}
    out = {}
    for key in ("primary", "secondary"):
        row = group.get(key) or {}
        minutes = row.get("windowDurationMins")
        used = row.get("usedPercent")
        reset = row.get("resetsAt")
        if (
            type(minutes) is int
            and minutes in (300, 10080)
            and type(used) is int
            and 0 <= used <= 100
            and type(reset) is int
            and 0 < reset < 253402300800
        ):
            out[str(minutes)] = {"remaining": 100 - used, "reset": reset}
    return out


def limits():
    exe = shutil.which("codex")
    if not exe:
        return {}
    allowed = {
        "USERPROFILE",
        "HOME",
        "APPDATA",
        "LOCALAPPDATA",
        "SYSTEMROOT",
        "TEMP",
        "TMP",
        "PATH",
        "CODEX_HOME",
        "PROGRAMFILES",
        "COMSPEC",
        "PATHEXT",
    }
    with subprocess.Popen(
        [exe, "app-server", "--stdio"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env={k: v for k, v in os.environ.items() if k.upper() in allowed},
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ) as proc:
        timer = Timer(20, proc.kill)
        timer.start()
        try:
            for i, method in enumerate(("initialize", "initialized", "account/rateLimits/read")):
                req = {"method": method}
                if i == 0:
                    req["params"] = {"clientInfo": {"name": "madk_observer", "version": "1.0"}}
                if i != 1:
                    req["id"] = i
                proc.stdin.write(json.dumps(req).encode() + b"\n")
                proc.stdin.flush()
                if i == 1:
                    continue
                for raw in proc.stdout:
                    reply = json.loads(raw)
                    if reply.get("id") == i:
                        if "error" in reply:
                            return {}
                        if i == 2:
                            return windows(reply["result"])
                        break
                else:
                    return {}
        finally:
            try:
                proc.stdin.close()
                proc.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                proc.kill()
            finally:
                timer.cancel()
    return {}


def publish(root, data):
    with NamedTemporaryFile(dir=root, delete=False) as tmp:
        tmp.write(json.dumps(data).encode())
    try:
        os.replace(tmp.name, root / "local-status.json")
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--until", type=int, help="Stop at this Unix timestamp")
    args = parser.parse_args()
    root = args.directory
    path = selected()
    quota = {}
    checked = 0
    while not (root / "observer.stop").exists() and (
        args.until is None or time.time() < args.until
    ):
        if not checked or not 0 <= time.time() - checked < 180:
            try:
                quota = limits()
            except (
                OSError,
                ValueError,
                AttributeError,
                TypeError,
                KeyError,
                subprocess.SubprocessError,
            ):
                quota = {}
            checked = int(time.time())
        try:
            state = execution(path, time.time())
        except (OSError, ValueError, OverflowError):
            state = "unknown"
        publish(
            root,
            {
                "heartbeat": int(time.time()),
                "execution": state,
                "checked": checked,
                "windows": quota,
            },
        )
        if args.once:
            break
        time.sleep(15)


if __name__ == "__main__":
    main()
