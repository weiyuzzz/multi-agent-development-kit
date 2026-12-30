"""Read one Codex quota snapshot for a trusted local Worker. Never log RPC data."""

from datetime import UTC, datetime

from ..planning import require


def _identity(reply):
    account = reply.get("account")
    require(isinstance(account, dict) and account.get("type") == "chatgpt", "Sign in first")
    user = reply.get("userId")
    email = account.get("email")
    route = reply.get("workspaceRouting")
    require(route is None or isinstance(route, dict), "Invalid workspace")
    workspace = route.get("chatgptAccountId") if route is not None else None
    fields = {
        "user": user, "email": email, "workspace": workspace,
        "name": account.get("workspaceName"), "plan": account.get("planType"),
    }
    require(
        all(value is None or isinstance(value, str) for value in fields.values())
        and any(value and value.strip() for value in (user, email))
        and (route is None or (workspace and workspace.strip())),
        "Unknown Worker identity",
    )
    return fields


def _check_restrictions(group):
    capped = group.get("spendControlReached")
    require(
        (capped is None or capped is False) and group.get("rateLimitReachedType") is None,
        "Provider usage restricted",
    )


def _bucket(reply):
    buckets = reply.get("rateLimitsByLimitId")
    require(buckets is None or isinstance(buckets, dict), "Invalid quota buckets")
    # An explicit map is authoritative. Never fill an empty Codex entry from another pool.
    group = buckets.get("codex") if buckets else reply.get("rateLimits")
    require(
        isinstance(group, dict) and group.get("limitId") in (None, "codex"),
        "Missing Codex quota",
    )
    allowed = reply.get("ordinaryUsageAllowed")
    require(allowed is None or allowed is True, "Provider usage restricted")
    _check_restrictions(group)
    # A denial on the same bucket still applies even if omitted from the newer view.
    legacy = reply.get("rateLimits")
    if buckets and isinstance(legacy, dict) and legacy.get("limitId") in (None, "codex"):
        _check_restrictions(legacy)
    return group


def _summary(group):
    windows = [group[k] for k in ("primary", "secondary") if group.get(k) is not None]
    require(windows, "Unknown quota")
    durations = set()
    for window in windows:
        require(isinstance(window, dict), "Invalid quota window")
        duration = window.get("windowDurationMins")
        used = window.get("usedPercent")
        reset = window.get("resetsAt")
        # A legacy single percentage can be unwindowed. Two readings must be distinct.
        require(
            ((duration is None and len(windows) == 1) or (type(duration) is int and duration > 0))
            and duration not in durations
            and type(used) is int and 0 <= used <= 100
            and type(reset) is int and 0 < reset < 253402300800,
            "Invalid quota window",
        )
        durations.add(duration)
    # Neither window may extend the other's validity or conceal its lower balance.
    return (
        100 - max(w["usedPercent"] for w in windows),
        datetime.fromtimestamp(min(w["resetsAt"] for w in windows), UTC),
    )


def read_dispatch_quota(server):
    def identity():
        return _identity(server.call("account/read", {"refreshToken": False}))

    before = identity()
    reply = server.call("account/rateLimits/read", {"excludeResetCreditDetails": True})
    observed = datetime.now(UTC)
    require(identity() == before, "Worker identity changed")
    # The usage account ID is not a user ID. Only compare it with workspace routing.
    account = reply.get("accountId")
    workspace = before["workspace"]
    if account is not None:
        require(
            isinstance(account, str) and account.strip() and (not workspace or workspace == account),
            "Quota account mismatch",
        )
    group = _bucket(reply)
    if group.get("planType") is not None and before["plan"] is not None:
        require(group["planType"] == before["plan"], "Quota plan mismatch")
    return observed, *_summary(group)
