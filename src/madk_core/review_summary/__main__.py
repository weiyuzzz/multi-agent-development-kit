"""离线核对已发布待审清单和最新进度缓存。"""

import argparse
import json
import sys
from pathlib import Path

from . import compare, summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--review-dir", required=True, type=Path)
    parser.add_argument("--cache-dir", required=True, type=Path)
    args = parser.parse_args(argv)
    result = compare(**vars(args))
    print(json.dumps(result, allow_nan=False))
    print(summary(result), file=sys.stderr)
    return int(bool(result["warnings"]))


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if not stream.isatty():
            stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
