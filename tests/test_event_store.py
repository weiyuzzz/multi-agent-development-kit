from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from madk_core.errors import ConflictError
from madk_core.event_store import JsonlEventStore


def event(event_id: str, idem: str) -> dict:
    return {
        "schema_version": "1.0",
        "event_id": event_id,
        "event_type": "test.created",
        "project_id": "project-a",
        "aggregate_type": "test",
        "aggregate_id": event_id,
        "actor_id": "test",
        "occurred_at": "2026-12-10T10:00:00Z",
        "recorded_at": "2026-12-10T10:00:00Z",
        "idempotency_key": idem,
        "expected_revision": None,
        "payload": {},
    }


class EventStoreTests(unittest.TestCase):
    def test_append_and_revision_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = JsonlEventStore(Path(tmp) / "events.jsonl")
            self.assertEqual(store.append(event("evt-1", "idem-1"), expected_revision=0), 1)
            with self.assertRaises(ConflictError):
                store.append(event("evt-2", "idem-2"), expected_revision=0)
            self.assertEqual(store.revision, 1)

    def test_idempotent_retry_does_not_duplicate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = JsonlEventStore(Path(tmp) / "events.jsonl")
            store.append(event("evt-1", "idem-1"))
            store.append(event("evt-2", "idem-1"))
            self.assertEqual(store.revision, 1)

    def test_duplicate_event_id_with_different_key_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = JsonlEventStore(Path(tmp) / "events.jsonl")
            store.append(event("evt-1", "idem-1"))
            with self.assertRaises(ConflictError):
                store.append(event("evt-1", "idem-2"))

    def test_snapshot_is_rebuildable_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = JsonlEventStore(Path(tmp) / "events.jsonl")
            target = Path(tmp) / "snapshots" / "current.json"
            store.write_snapshot(target, {"revision": 2, "ok": True})
            self.assertIn('"revision": 2', target.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
