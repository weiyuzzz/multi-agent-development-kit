"""Export one #81 snapshot without shell redirection."""

import argparse
import sys
from pathlib import Path

from . import export


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--cache-dir", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path, help="JSON outside cache directory")
    parser.add_argument("--live", action="store_true", help="refresh anonymously from GitHub")
    parser.add_argument("--overwrite", action="store_true", help="allow atomic replacement")
    args = parser.parse_args(argv)
    try:
        export(args.cache_dir, args.output, live=args.live, overwrite=args.overwrite)
    except KeyboardInterrupt:
        return 130
    except FileExistsError:
        print("Output exists. Choose a new path or use --overwrite.", file=sys.stderr)
        return 1
    except (ValueError, TypeError, OSError, RuntimeError):
        print("Export failed. Check paths, file access and fresh #81 cache.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
