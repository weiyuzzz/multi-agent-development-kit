"""Local synthetic demonstration. No network, credentials or persistent sessions."""

import argparse
import sys
from datetime import UTC, datetime, timedelta

from ..web_access import Authority, Grant, ReadAPI
from . import render


def demo(leader=False):
    now = datetime.now(UTC).replace(microsecond=0)
    authority = Authority(leaders={"atlas": "alice"}, clock=lambda: now)
    projects = ("atlas",) if leader else ("atlas", "orbit")
    subject = "alice" if leader else "operator"
    authority.provision(subject, Grant("leader" if leader else "admin", frozenset(projects)))
    snapshot = {
        "projects": [{"project_id": "atlas"}, {"project_id": "orbit"}],
        "assignments": [],
        "workers": [],
        "sessions": [],
    }
    for i, (name, status, age) in enumerate(
        [
            ("codex-01", "active", 1),
            ("muse-02", "blocked", 9),
            ("codex-03", "reserved", 2),
            ("atlas-04", "handed_off", None),
            ("muse-05", "active", 1),
            ("atlas-06", "in_review", 3),
        ],
        start=1,
    ):
        assignment = f"asg_20{i}"
        session = None if status == "reserved" else f"run-{i}"
        common = {"project_id": "atlas", "agent_id": name, "assignment_id": assignment}
        beat = (now - timedelta(minutes=age)).isoformat().replace("+00:00", "Z") if age else None
        snapshot["workers"].append(
            {
                **common,
                "membership": "enabled",
                "heartbeat_at": beat,
                "availability": "online",
                "quota_remaining_percent": i * 13,
            }
        )
        snapshot["assignments"].append(
            {
                **common,
                "issue_ref": f"demo/atlas#{90 - i}",
                "session_id": session,
                "status": status,
                "lease_status": "held" if session else "unknown",
            }
        )
        if session:
            snapshot["sessions"].append(
                {
                    **common,
                    "session_id": session,
                    "heartbeat_at": beat,
                    "status": "unknown" if age is None else "active",
                }
            )
    session = authority.issue(subject, ttl=timedelta(minutes=1))
    try:
        return render(ReadAPI(authority, snapshot), session, projects)
    finally:
        authority.logout(session)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--leader", action="store_true", help="Simulate the atlas Leader")
    sys.stdout.buffer.write(demo(parser.parse_args().leader).encode())
