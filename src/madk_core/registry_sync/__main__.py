"""Queue and replay local Registry Sync inputs or show one project view."""

import argparse
import json
import sqlite3
from pathlib import Path

from ..event_store import JsonlEventStore
from ..models import utc_now
from . import PendingSyncError, RegistrySync


def _batch(args):
    if not args.events.is_file():
        raise ValueError("Expected an existing Ownership Event JSONL file")
    for revision, event in enumerate(JsonlEventStore(args.events).read_all(), args.first_revision):
        expected = event.get("expected_revision")
        if expected is not None:
            if type(expected) is not int:
                raise ValueError("Expected an integer Ownership Event expected_revision")
            revision = expected + 1
        yield revision, event


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path, required=True)
    commands = parser.add_subparsers(dest="action", required=True)
    queue = commands.add_parser("queue")
    queue.add_argument("project")
    queue.add_argument("events", type=Path)
    queue.add_argument("--head", type=int, required=True)
    queue.add_argument("--first-revision", type=int, default=1)
    queue.add_argument("--synced-at")
    queue.add_argument("--snapshot", type=Path)
    offline = commands.add_parser("unavailable")
    offline.add_argument("project")
    commands.add_parser("recover")
    pull = commands.add_parser("pull", help="Import named private project histories once")
    pull.add_argument("--github-user-id", type=int, required=True)
    pull.add_argument("--source", nargs=3, action="append", required=True,
                       metavar=("PROJECT", "OWNER/REPO", "REPO_ID"))
    show = commands.add_parser("show")
    show.add_argument("project")
    show.add_argument("--generated-at")
    audit = commands.add_parser(
        "audit-suspension", help="Private admin checks only. Does not grant clearance."
    )
    audit.add_argument("account")
    audit.add_argument(
        "--expect", nargs=3, action="append", required=True, metavar=("PROJECT", "REV", "EVENT_ID")
    )
    args = parser.parse_args(argv)

    try:
        if args.action == "audit-suspension" and not all(
            (args.state_dir / name).is_file() and (args.state_dir / name).stat().st_size
            for name in ("sync.sqlite3", "usage.sqlite3")
        ):
            raise ValueError("Expected an existing Registry Sync directory")
        sync = RegistrySync(args.state_dir)
        if args.action == "pull":
            from ..device import GhClient
            from .pull import sweep

            report = sweep(sync, GhClient(), args.github_user_id, args.source)
            print(json.dumps(report))
            return int(any(row["status"] != "imported" for row in report["projects"]))
        if args.action == "audit-suspension":
            heads = [(project, int(rev), anchor) for project, rev, anchor in args.expect]
            result = sync.suspension_audit(args.account, heads)
            print(json.dumps(result, indent=2))
            return int(result["status"] == "blocked")
        if args.action == "queue":
            snapshot = (
                json.loads(args.snapshot.read_text(encoding="utf-8")) if args.snapshot else None
            )
            if args.snapshot and not isinstance(snapshot, dict):
                raise ValueError("Expected a Project snapshot object")
            job_id = sync.enqueue(
                args.project,
                _batch(args),
                through_revision=args.head,
                synced_at=utc_now() if args.synced_at is None else args.synced_at,
                snapshot=snapshot,
            )
            result = {"job_id": job_id, "state": "pending"}
        elif args.action == "unavailable":
            result = {"job_id": sync.enqueue_unavailable(args.project), "state": "pending"}
        elif args.action == "recover":
            outcomes = sync.recover()
            print(json.dumps(outcomes, indent=2))
            return int(any(job["state"] == "rejected" for job in outcomes))
        else:
            result = sync.report(args.project, generated_at=args.generated_at)
        print(json.dumps(result, indent=2, ensure_ascii=True))
    except (PendingSyncError, OSError, ValueError, TypeError, sqlite3.Error) as exc:
        if args.action == "pull":
            parser.exit(1, "Project sync unavailable. Check sources and recover local writes.\n")
        if args.action == "audit-suspension":
            parser.exit(1, "Suspension audit unavailable. Verify inputs and recover pending jobs.\n")
        parser.exit(1, f"Registry Sync: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
