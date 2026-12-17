"""Admin-only local observation, independent of dispatch and account records."""

import json

from .account_pool import AccountPool


def observation(root, now):
    empty = {
        "status": "unconnected",
        "heartbeat": None,
        "execution": "unknown",
        "checked": None,
        "windows": {},
    }
    path = root / "local-status.json"
    if not path.exists():
        return empty
    empty["status"] = "unknown"
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 4096:
            return empty
        data = json.loads(path.read_bytes())
        beat = data["heartbeat"]
        if type(beat) is not int or not 0 < beat <= now:
            return empty
        if now - beat > 60:
            return {**empty, "status": "lost", "heartbeat": beat}
        result = {**empty, "status": "online", "heartbeat": beat}
        state = data.get("execution")
        if state in ("active", "completed", "aborted"):
            result["execution"] = state
        checked = data.get("checked")
        if (
            type(checked) is int
            and 0 < checked <= beat
            and now - checked <= 240
            and isinstance(data.get("windows"), dict)
        ):
            result["checked"] = checked
            for key in ("300", "10080"):
                window = data["windows"].get(key)
                if not isinstance(window, dict):
                    continue
                remaining = window.get("remaining")
                reset = window.get("reset")
                if (
                    type(remaining) is int
                    and 0 <= remaining <= 100
                    and type(reset) is int
                    and now < reset < 253402300800
                ):
                    result["windows"][key] = {"remaining": remaining, "reset": reset}
        return result
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError, OSError):
        return empty


def devices(root, now):
    result = observation(root, now)
    profiles, _ = AccountPool(root).load()
    result["unconnected"] = sorted(
        {p["binding"]["device"] for p in profiles.values() if "binding" in p}
    )
    return result
