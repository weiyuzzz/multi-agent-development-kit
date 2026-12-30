"""Local, single-project accounting from administrator-selected inputs only."""

import argparse
import json
import sqlite3
from pathlib import Path

from ..overview.trace import _unique
from . import Ledger, LedgerConflict, bindings


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)


def records(path):
    with path.open(encoding="utf-8-sig") as source:
        for line in source:
            if len(line) > 65536:
                raise ValueError
            yield json.loads(line, object_pairs_hook=_unique)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--project", required=True)
    sub = parser.add_subparsers(dest="command", required=True)
    ingest = sub.add_parser("ingest")
    ingest.add_argument("samples", type=Path)
    ingest.add_argument("--snapshot", type=Path)
    ingest.add_argument("--session-links", type=Path)
    ingest.add_argument("--repository")
    pricing = sub.add_parser("prices")
    pricing.add_argument("version")
    pricing.add_argument("file", type=Path)
    report = sub.add_parser("report")
    report.add_argument("--prices")
    report.add_argument("--offset-minutes", type=int, default=0)
    report.add_argument("--export", type=Path)
    args = parser.parse_args(argv)
    try:
        book = Ledger(args.ledger, args.project, read_only=args.command == "report")
        try:
            if args.command == "ingest":
                supplied = (args.repository, args.snapshot, args.session_links)
                verified = {}
                if any(supplied):
                    if not all(supplied):
                        raise ValueError
                    snapshot = read_json(args.snapshot)
                    if snapshot["project_id"] != args.project:
                        raise ValueError
                    verified = bindings(snapshot, args.repository, args.session_links)
                result = book.ingest(records(args.samples), verified)
            elif args.command == "prices":
                book.prices(args.version, read_json(args.file))
                result = {"registered": True}
            elif args.export:
                book.export(args.export, args.prices, args.offset_minutes)
                result = {"exported": True}
            else:
                result = book.report(args.prices, args.offset_minutes, redacted=False)
            print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        finally:
            book.close()
    except LedgerConflict as exc:
        parser.error(str(exc))
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError, sqlite3.Error):
        parser.error("Cannot process private usage. Check project, inputs and output path.")


if __name__ == "__main__":
    main()
