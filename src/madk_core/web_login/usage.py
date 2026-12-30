"""Expose project-local evidence only. Missing data never releases a lease."""

from datetime import UTC, datetime

from flask import abort, jsonify

from ..registry_sync import PendingSyncError, RegistrySync


def freshness(stamp, now, reset=None):
    if not stamp:
        return "missing"
    age = (now - datetime.fromisoformat(stamp)).total_seconds()
    if age < 0:
        return "future"
    if age > 900 or (reset and now >= datetime.fromisoformat(reset)):
        return "stale"
    return "fresh"


def view(sync, project, now):
    if not sync:
        return {
            "project": project,
            "status": "unseen",
            "time": None,
            "freshness": "missing",
            "accounts": [],
        }
    data = sync.report(project, generated_at=now.isoformat(), local_quota=True)
    meta = data["sync"]
    accounts = {}
    for m in data["members"]:
        key = m["account_id"]
        accounts[key] = {"id": key, "leases": [], "quotas": []}
    for row in data["usage"]["active_usage"]:
        accounts[row["account_id"]]["leases"].append(
            {k: row[k] for k in ("lease_id", "agent_id", "last_synced_at", "acquired_at")}
        )
    for q in data["quotas"]:
        accounts[q["account_id"]]["quotas"].append(
            {**q, "freshness": freshness(q["observed_at"], now, q.get("reset_at"))}
        )
    return {
        "project": project,
        "status": meta["status"],
        "time": meta["last_synced_at"],
        "freshness": freshness(meta["last_synced_at"], now),
        "accounts": list(accounts.values()),
    }


def install_usage(app, authorize, root):
    from .local_status import devices

    @app.get("/api/usage")
    def usage():
        with authorize() as grant:
            if grant.role == "worker":
                abort(403)
            try:
                files = [root / "sync.sqlite3", root / "usage.sqlite3"]
                if root.is_symlink() or any(p.is_symlink() for p in files):
                    raise ValueError
                if any(p.exists() for p in files) and not all(p.is_file() for p in files):
                    raise ValueError
                sync = RegistrySync(root) if files[0].is_file() and grant.projects else None
                now = datetime.now(UTC)
                return jsonify(
                    mode="isolated",
                    generated_at=now.isoformat(),
                    projects=[view(sync, p, now) for p in grant.projects],
                    **(
                        {"devices": devices(root.parent, now.timestamp())}
                        if grant.role == "admin"
                        else {}
                    ),
                )
            except (OSError, ValueError, TypeError, KeyError, PendingSyncError):
                return jsonify(error="unavailable"), 503
