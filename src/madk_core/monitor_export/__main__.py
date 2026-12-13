"""Export one synthetic workers snapshot through the loopback API."""

import argparse
from pathlib import Path

from . import export


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, choices=("alpha", "beta"))
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        export(args.project, args.output)
    except FileExistsError:
        parser.exit(1, "Destination already exists. Choose a new file.\n")
    except Exception:  # noqa: BLE001 - keep transport and filesystem errors private
        parser.exit(1, "Export failed. Check the local service and destination.\n")
    print("Exported monitoring v1 workers snapshot.")


if __name__ == "__main__":
    main()
