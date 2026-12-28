"""Read-only dispatch suggestions derived from quota readings and occupancy.

Suggestions never authorize dispatch, pause, resume or reassignment. A user
pause is never cleared by a quota reading, and unknown quota is never treated
as available capacity: it is reported for manual verification instead.
"""

from __future__ import annotations

from math import isfinite

PAUSE_THRESHOLD_PERCENT = 15
_BUSY_STATES = ("active", "reserved", "delivered", "handed_off")


def _remaining(quota):
    """Normalize a quota hint or sync-summary row to (state, remaining|None)."""
    if not isinstance(quota, dict):
        return "unknown", None
    hint = quota.get("hint")
    if hint == "verify":
        return quota.get("state") or "unknown", None
    value = quota.get("remaining_percent", quota.get("value"))
    if quota.get("state") not in (None, "known") or value is None:
        return quota.get("state") or "unknown", None
    if type(value) not in (int, float) or not isfinite(value) or not 0 <= value <= 100:
        return "conflict", None
    return "known", value


def _counts(worker):
    counts = worker.get("counts") or {}
    return {state: int(counts.get(state) or 0) for state in _BUSY_STATES}


def suggest_schedule(workers, *, pause_threshold=PAUSE_THRESHOLD_PERCENT, accounts=None,
                     keep_aliases=False):
    """Rank dispatch candidates from worker rows carrying quota hints.

    Each worker row needs ``worker`` and ``registration``; ``counts`` groups
    unresolved assignments by state and ``quota`` is a leader-status quota
    hint or a quota sync summary row. ``latest`` (state/assignment/issue) is
    used only to name reassignment candidates.
    """
    if not 0 <= pause_threshold <= 100:
        raise ValueError("pause_threshold must be between 0 and 100")
    available, pause, verify, busy, unavailable = [], [], [], [], []
    accounts = accounts or {}
    occupied = {accounts.get(w["worker"], w["worker"]) for w in workers if any(_counts(w).values())}
    for worker in workers:
        name = worker["worker"]
        counts = _counts(worker)
        state, remaining = _remaining(worker.get("quota"))
        if worker.get("registration") != "enabled":
            unavailable.append({"worker": name, "reason": "not_enabled"})
            continue
        if state != "known" or remaining is None:
            if state == "known":
                state = "unverified"
            verify.append({"worker": name, "reason": f"quota_{state}"})
        elif remaining <= pause_threshold:
            pause.append(
                {"worker": name, "remaining_percent": remaining, "reason": "low_quota"}
            )
        if accounts.get(name, name) in occupied:
            busy.append({"worker": name, "counts": counts, "reason": "occupied"})
        elif state == "known" and remaining > pause_threshold:
            beat = worker.get("heartbeat")
            if "heartbeat" in worker and not (
                isinstance(beat, dict) and beat.get("availability") == "online"
                and beat.get("freshness") == "fresh"
            ):
                verify.append({"worker": name, "reason": "heartbeat_unverified"})
            else:
                available.append({"worker": name, "remaining_percent": remaining})
    available.sort(key=lambda row: (-row["remaining_percent"], row["worker"]))
    unique = {}
    for row in available:
        unique.setdefault(accounts.get(row["worker"], row["worker"]), row)
    if not keep_aliases:
        available = list(unique.values())
    for rank, row in enumerate(available, 1):
        row["rank"] = rank
    paused = {row["worker"] for row in pause}
    reassign = []
    targets = (row["worker"] for row in unique.values())
    for worker in sorted(workers, key=lambda w: w["worker"]):
        latest = worker.get("latest") or {}
        if worker["worker"] not in paused or latest.get("state") not in ("active", "reserved"):
            continue
        target = next(targets, None)
        reassign.append(
            {
                "worker": worker["worker"],
                "assignment": latest.get("assignment"),
                "issue": latest.get("issue"),
                "suggested_worker": target,
                "reason": "low_quota" if target else "no_available_worker",
            }
        )
    return {
        "execution_authorized": False,
        "pause_threshold_percent": pause_threshold,
        "available": available,
        "pause": pause,
        "verify": verify,
        "busy": busy,
        "unavailable": unavailable,
        "reassign": reassign,
    }
