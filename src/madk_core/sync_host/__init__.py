"""Manually supervised, offline MADK synchronization pilot."""

import json
import sqlite3
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from ..errors import ConflictError
from ..registry_sync import RegistrySync
from ..usage_index import UsageIndex
from .registry import drain
from .store import connect, exclusive, now


def _log(code):
    # Never interpolate exceptions, input identifiers, events or local paths.
    print(json.dumps({"schema_version": "1.0", "at": now(), "code": code}), flush=True)


def _apply(index, row, timestamp):
    batch = json.loads(row["batch"])
    if batch["schema_version"] != "1.0":
        raise ValueError("Unsupported source batch")
    index.ingest(
        batch["project"],
        batch["events"],
        through_revision=batch["head"],
        synced_at=timestamp,
        snapshot=batch["snapshot"],
    )


def _path(root, generation):
    return root / f"usage-{generation}.sqlite3"


def _rebuild(root, db, generation):
    # Publish the new generation only after replay and projection both succeed.
    with TemporaryDirectory(dir=root) as temp:
        path = Path(temp) / "fresh.sqlite3"
        index = UsageIndex(path)
        for row in db.execute("SELECT * FROM source WHERE synced IS NOT NULL ORDER BY seq"):
            _apply(index, row, row["synced"])
        index.report()
        path.replace(_path(root, generation + 1))
        with db:
            db.execute("UPDATE control SET generation=generation+1")


def _consume(root, db, generation, interval, after_import):
    path = _path(root, generation)
    if (not path.exists() or not path.stat().st_size) and db.execute(
        "SELECT 1 FROM source WHERE synced IS NOT NULL"
    ).fetchone():
        raise ValueError("Rebuild missing cache")
    index = UsageIndex(path)
    registry = None
    _log("started")
    while True:
        with db:
            db.execute("UPDATE control SET heartbeat=?", (now(),))
            state = db.execute("SELECT * FROM control").fetchone()
            if state["stopping"]:
                return
            row = (
                None
                if state["offline"]
                else db.execute(
                    "SELECT * FROM source WHERE synced IS NULL ORDER BY seq LIMIT 1"
                ).fetchone()
            )
        if not state["offline"] and (root / "registry").is_dir():
            # Verify the pair on startup and before replay, not on every idle tick.
            first_poll = registry is None
            if first_poll:
                registry = RegistrySync(root / "registry")
            if first_poll or registry.has_pending():
                outcome = drain(registry)
                if outcome["applied"]:
                    _log("registry_applied")
                if outcome["rejected"]:
                    _log("registry_rejected")
        if row is None:
            time.sleep(interval)
            continue
        timestamp = now()
        _apply(index, row, timestamp)
        if after_import:
            after_import()
        with db:
            db.execute("UPDATE source SET synced=? WHERE seq=?", (timestamp, row["seq"]))
        _log("acknowledged")


def serve(root: Path, *, rebuild=False, interval=0.2, after_import=None):
    """Run to cooperative stop, or rebuild the acknowledged prefix and exit."""
    if not 0.01 <= interval <= 2:
        raise ValueError("Invalid poll interval")
    root.mkdir(parents=True, exist_ok=True)
    with exclusive(root), connect(root) as db:
        with db:
            db.execute(
                "UPDATE control SET phase=?, stopping=0, heartbeat=?",
                ("rebuilding" if rebuild else "running", now()),
            )
            generation = db.execute("SELECT generation FROM control").fetchone()[0]
        phase = "failed"
        try:
            if rebuild:
                _rebuild(root, db, generation)
                _log("rebuilt")
            else:
                _consume(root, db, generation, interval, after_import)
            phase = "stopped"
        except KeyboardInterrupt:
            if rebuild:
                _log("interrupted")
                return 1
            phase = "stopped"
        except ConflictError:
            _log("source_conflict")
            return 1
        except (ValueError, KeyError, TypeError, OverflowError, IndexError):
            _log("check_source_or_rebuild")
            return 1
        except (OSError, sqlite3.Error):
            _log("storage_error")
            return 1
        finally:
            with db:
                db.execute("UPDATE control SET phase=?, stopping=0, heartbeat=?", (phase, now()))
        _log("stopped")
        return 0
