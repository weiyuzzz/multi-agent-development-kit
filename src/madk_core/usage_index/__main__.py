"""Import exported Project Ownership Events into a local SQLite usage index."""

import argparse
import json
import sqlite3
from pathlib import Path

from ..errors import ConflictError
from ..event_store import JsonlEventStore
from ..models import utc_now
from . import UsageIndex


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    commands = parser.add_subparsers(dest="action", required=True)
    ingest = commands.add_parser("ingest")
    ingest.add_argument("project")
    ingest.add_argument("events", type=Path)
    ingest.add_argument("--head", type=int, required=True)
    ingest.add_argument("--first-revision", type=int, default=1)
    ingest.add_argument("--synced-at")
    ingest.add_argument("--snapshot", type=Path)
    unavailable = commands.add_parser("unavailable")
    unavailable.add_argument("project")
    show = commands.add_parser("show")
    show.add_argument("--project")
    show.add_argument("--generated-at")
    args = parser.parse_args(argv)

    try:
        index = UsageIndex(args.db)
        if args.action == "ingest":
            if not args.events.is_file():
                raise ValueError("Expected an existing Ownership Event JSONL file")
            events = JsonlEventStore(args.events).read_all()
            positioned_events = []
            for position, event in enumerate(events, args.first_revision):
                expected = event.get("expected_revision")
                if expected is not None:
                    if type(expected) is not int:
                        raise ValueError("Expected an integer Ownership Event expected_revision")
                    position = expected + 1
                positioned_events.append((position, event))
            snapshot = (
                json.loads(args.snapshot.read_text(encoding="utf-8")) if args.snapshot else None
            )
            if args.snapshot and not isinstance(snapshot, dict):
                raise ValueError("Expected a Project snapshot JSON object")
            index.ingest(
                args.project,
                positioned_events,
                through_revision=args.head,
                synced_at=utc_now() if args.synced_at is None else args.synced_at,
                snapshot=snapshot,
            )
        elif args.action == "unavailable":
            index.mark_unavailable(args.project)
        else:
            print(
                json.dumps(
                    index.report(generated_at=args.generated_at, project=args.project),
                    indent=2,
                    ensure_ascii=True,
                )
            )
    except (ConflictError, OSError, ValueError, TypeError, sqlite3.Error) as exc:
        parser.exit(1, f"Usage index: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
