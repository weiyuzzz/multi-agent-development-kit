"""Inspect only candidate notifications for the fixed Worker and public issue."""

import argparse
import json
from pathlib import Path

from . import inspect


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, required=True)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args(argv)
    result = inspect(args.cache_dir, live=args.live)
    print(json.dumps(result))
    return int(result["error_code"] is not None)


if __name__ == "__main__":
    raise SystemExit(main())
