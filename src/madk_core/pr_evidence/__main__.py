"""Verify the fixed public acceptance PR using anonymous read-only evidence."""

import argparse
import json

from . import check


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="allow anonymous HTTPS GET requests")
    args = parser.parse_args(argv)
    outcome = check(live=args.live)
    print(json.dumps(outcome, ensure_ascii=True))
    return {"match": 0, "mismatch": 1, "unknown": 2}[outcome["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
