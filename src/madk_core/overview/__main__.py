"""Render the synthetic demo or one private GitHub project."""

import argparse
import os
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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--leader", action="store_true", help="Simulate the atlas Leader")
    mode.add_argument(
        "--project-repository", metavar="OWNER/REPO", help="Read a private Project via GITHUB_TOKEN"
    )
    args = parser.parse_args(argv)
    if args.project_repository is None:
        html = demo(args.leader)
    else:
        from .github import SnapshotClient, github_page

        try:
            html = github_page(SnapshotClient(os.environ["GITHUB_TOKEN"]), args.project_repository)
        except Exception:  # noqa: BLE001 - never emit API errors or private record contents
            parser.error(
                "GitHub snapshot unavailable. Check access, project data and event history."
            )
    sys.stdout.buffer.write(html.encode())


if __name__ == "__main__":
    main()
