"""Prepare or reconcile a simulated assignment workspace from local inputs."""

import argparse
import json
import sqlite3
from pathlib import Path

from ..worker_host.store import HostControl, StateStore
from . import IntakePreflight, LocalBinding


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "reconcile"))
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--host-state-dir", type=Path, required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--worker", required=True)
    parser.add_argument("--packet", type=Path, required=True)
    parser.add_argument("--repository", required=True, help="Synthetic owner/repo binding")
    parser.add_argument("--source", type=Path, required=True, help="Local Git repository")
    parser.add_argument("--expected-commit", required=True)
    args = parser.parse_args(argv)
    try:
        if not (args.host_state_dir / "worker-host.sqlite3").is_file():
            raise ValueError("Expected an existing local Worker Host state directory")
        packet = json.loads(args.packet.read_text(encoding="utf-8-sig"))
        control = HostControl(StateStore(args.host_state_dir), args.project, args.worker)
        preflight = IntakePreflight(args.state_dir, control)
        binding = LocalBinding(args.repository, args.source, args.expected_commit)
        action = preflight.prepare if args.action == "prepare" else preflight.reconcile
        decision = action(packet, binding)
    except (OSError, ValueError, sqlite3.Error):
        parser.exit(2, "Intake preflight could not open or initialize its local inputs.\n")
    print(json.dumps(decision.to_dict(), ensure_ascii=True, indent=2))
    return int(decision.outcome == "blocked")


if __name__ == "__main__":
    raise SystemExit(main())
