"""One-shot open Issue and PR inventory for this public toolkit repository."""

import argparse
import json
from pathlib import Path

from . import progress


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--cache-dir", type=Path, required=True)
    parser.add_argument("--live", action="store_true", help="Perform one anonymous GET pass")
    args = parser.parse_args()
    result = progress(args.cache_dir, live=args.live)
    print(json.dumps(result))
    return int(result["status"] != "fresh")


if __name__ == "__main__":
    raise SystemExit(main())
