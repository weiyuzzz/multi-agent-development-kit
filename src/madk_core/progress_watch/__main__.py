"""Run a bounded manual public progress refresh and emit one JSON object per round."""

import argparse
import json
from pathlib import Path

from . import MIN_INTERVAL, watch


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, required=True)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--cycles", type=int, default=1)
    parser.add_argument(
        "--interval", type=float, default=MIN_INTERVAL, help="seconds between rounds"
    )
    args = parser.parse_args(argv)
    try:
        return watch(**vars(args), emit=lambda row: print(json.dumps(row), flush=True))
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
