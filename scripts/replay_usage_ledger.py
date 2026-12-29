"""Offline generated replay. No access to Codex, account data or external stores."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from madk_core.usage_ledger import Ledger


def replay(count=100_000):
    start = datetime(2026, 1, 1, tzinfo=UTC)
    stages = ("execution", "rework", "review", "handoff")
    scope = {("replay", str(i), "s", str(i)): "org/issue#1" for i in range(4)}

    def rows():
        for index in range(count):
            slot = index % 4
            yield {
                "project_id": "replay",
                "assignment_id": str(slot),
                "session_id": "s",
                "counter_id": str(slot),
                "epoch": "first",
                "model": "sample",
                "origin": "receipt",
                "stage": stages[slot],
                "total": index // 4,
                "observed_at": (start + timedelta(seconds=index)).isoformat(),
                "components": None,
            }

    begin = monotonic()
    with TemporaryDirectory() as folder:
        path = Path(folder) / "ledger.sqlite"
        book = Ledger(path, "replay")
        try:
            first = book.ingest(rows(), scope)
            expected = count - 4
            direct = book.report()["total_tokens"]
        finally:
            book.close()
        book = Ledger(path, "replay")
        try:
            repeated = book.ingest(rows(), scope)
            after = book.report()["total_tokens"]
        finally:
            book.close()
    if not expected == direct == after:
        raise RuntimeError("Reconciliation mismatch")
    return {
        "events": count,
        "expected": expected,
        "first": direct,
        "replayed": after,
        "difference": after - expected,
        "initial_counts": first,
        "replay_counts": repeated,
        "seconds": round(monotonic() - begin, 3),
    }


if __name__ == "__main__":
    print(json.dumps(replay()))
