"""Publish a complete observation before advancing the single-writer cursor."""

import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path

from . import classify, observe


def _load(path):
    if path.is_symlink():
        raise ValueError
    if not path.exists():
        return {}
    cursor = json.loads(path.read_text(encoding="utf-8"))
    if set(cursor) != {"review_inbox_version", "seen"} or cursor["review_inbox_version"] != "1.0":
        raise ValueError
    seen = cursor["seen"]
    if not isinstance(seen, dict):
        raise TypeError
    for number, value in seen.items():
        if (
            not re.fullmatch("[1-9][0-9]*", number)
            or set(value) != {"head", "digest"}
            or not re.fullmatch("[0-9a-f]{40}", value["head"])
            or not re.fullmatch("[0-9a-f]{64}", value["digest"])
        ):
            raise ValueError
    return seen


def _save(path, seen):
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as stream:
            tmp = Path(stream.name)
            json.dump({"review_inbox_version": "1.0", "seen": seen}, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser()
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--cache-dir", type=Path)
    source.add_argument("--live", action="store_true")
    parser.add_argument("--pr", type=int)
    parser.add_argument("--cursor", required=True, type=Path)
    args = parser.parse_args(argv)
    if args.pr is not None and (not args.live or not 0 < args.pr < 2**63):
        parser.error("--pr requires --live and a positive PR number")
    try:
        seen = _load(args.cursor)
        report = observe(args.cache_dir, live=args.live, number=args.pr)
        current = classify(report, seen)
        print(json.dumps(report), flush=True)
        if report["error"]:
            return 1
        if current != seen:
            _save(args.cursor, current)
        return 0
    except (ValueError, TypeError, OSError, RecursionError):
        print("review_inbox_io_error", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
