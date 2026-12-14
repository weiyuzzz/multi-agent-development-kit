"""Render the synthetic demo or one private GitHub project."""

import argparse
import os
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ..web_access import Authority, Grant, ReadAPI
from . import render


def demo(leader=False, live=None):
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
        return render(ReadAPI(authority, snapshot), session, projects, live=live)
    finally:
        authority.logout(session)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--leader", action="store_true", help="Simulate the atlas Leader")
    mode.add_argument(
        "--project-repository", metavar="OWNER/REPO", help="Read a private Project via GITHUB_TOKEN"
    )
    parser.add_argument("--host-state-dir", type=Path, metavar="DIR",
                        help="Read local Worker Host heartbeats for the selected GitHub project")
    parser.add_argument("--refresh-seconds", type=int, default=0,
                        help="Timed page reload interval (0=off, 5..3600)")
    parser.add_argument("--write-base-url", metavar="URL",
                        help="Loopback write API origin, enables write controls")
    parser.add_argument("--watch", type=int, default=0, metavar="SECONDS",
                        help="Regenerate snapshot every SECONDS (requires --output)")
    parser.add_argument("--output", metavar="FILE", help="Write snapshot to FILE atomically")
    args = parser.parse_args(argv)
    from .live import LiveConfig

    try:
        live = LiveConfig(refresh_seconds=args.refresh_seconds,
                          write_base_url=args.write_base_url)
    except ValueError as error:
        parser.error(str(error))
    if args.host_state_dir is not None and not args.project_repository:
        parser.error("--host-state-dir requires --project-repository")
    if args.watch and not args.output:
        parser.error("--watch requires --output")
    def build():
        if args.project_repository is None:
            return demo(args.leader, live=live)
        from .github import SnapshotClient, github_page

        return github_page(
            SnapshotClient(os.environ["GITHUB_TOKEN"]), args.project_repository, live=live,
            host_state_dir=args.host_state_dir,
        )

    def emit():
        try:
            html = build()
        except Exception:  # noqa: BLE001 - never emit API errors or private record contents
            parser.error(
                "GitHub snapshot unavailable. Check access, project data and event history."
            )
        if args.output:
            tmp = args.output + ".tmp"
            with open(tmp, "wb") as handle:
                handle.write(html.encode())
            os.replace(tmp, args.output)
        else:
            sys.stdout.buffer.write(html.encode())

    emit()
    while args.watch:
        time.sleep(args.watch)
        emit()


if __name__ == "__main__":
    main()
