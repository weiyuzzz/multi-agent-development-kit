"""Admin-only local observation, independent of dispatch and account records."""

import json
import re

from ..windows_monitor.relay import valid
from .account_pool import AccountPool
from .accounts import AccountJournal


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
            tag = data.get("identity")
            if isinstance(tag, str) and re.fullmatch("[0-9a-f]{24}", tag):
                result["identity"] = tag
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


def sources(root, now):
    rows = {"local": observation(root, now)}
    base = root / "devices"
    if base.is_dir() and not base.is_symlink():
        for path in sorted(base.iterdir()):
            if valid(path.name) and path.is_dir() and not path.is_symlink():
                rows[path.name] = observation(path, now)
    return rows


def devices(root, now):
    rows = sources(root, now)
    profiles, _ = AccountPool(root).load()
    active = {
        a["account_id"] for a in AccountJournal(root).read()["accounts"] if a["status"] == "active"
    }
    unconnected = set()
    for account, profile in profiles.items():
        binding = profile.get("binding")
        if not binding or account not in active:
            continue
        name = binding["device"]
        if name not in rows:
            unconnected.add(name)
            continue
        row = rows[name]
        if binding.get("identity"):
            if row.get("identity") == binding["identity"]:
                row["account"] = account
            elif row.get("identity"):
                row.setdefault("otherAccounts", []).append(account)
    result = rows.pop("local")
    result["unconnected"] = sorted(unconnected)
    result["remote"] = [{"device": name, **row} for name, row in rows.items()]
    return result
