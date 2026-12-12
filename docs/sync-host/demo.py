"""Queue the opening alpha events from the #67 offline demo, or inspect its cache."""

import argparse
import json
from pathlib import Path
from runpy import run_path

from madk_core.enums import EventType
from madk_core.sync_host.store import enqueue, health
from madk_core.usage_index import UsageIndex


def seed(root):
    demo = run_path(str(Path(__file__).resolve().parents[1] / "usage-index/demo.py"))
    event = demo["event"]
    events = [
        event(
            "alpha",
            1,
            EventType.SESSION_REGISTERED,
            "session",
            "s1",
            account_id="shared",
            agent_id="worker-a",
        ),
        event(
            "alpha",
            2,
            EventType.ASSIGNMENT_STARTED,
            "assignment",
            "a1",
            session_id="s1",
            lease_id="lease-1",
        ),
        event("alpha", 3, EventType.ASSIGNMENT_RESERVED, "assignment", "next", session_id="s1"),
    ]
    enqueue(root, "alpha", events, head=3, observed_at=demo["TIMESTAMP"])


def report(root):
    generation = health(root)["generation"]
    path = root / f"usage-{generation}.sqlite3"
    if not path.is_file():
        raise SystemExit("Missing cache")
    result = UsageIndex(path).report()
    print(
        json.dumps(
            {
                "revision": result["usage"]["revision"],
                "active": len(result["usage"]["active_usage"]),
            }
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["seed", "report"])
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    (seed if args.command == "seed" else report)(args.root)
