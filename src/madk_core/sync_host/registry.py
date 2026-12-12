"""Local export bridge. RegistrySync owns its inbox, projections and cursors."""

from ..event_store import JsonlEventStore
from ..registry_sync import RegistrySync
from .store import exclusive, health, now


def queue_export(root, project, path, *, head, synced_at=None, revisions=None):
    """Stage a trusted, revision-bearing local JSONL export, optionally a subset."""
    if type(head) is not int or head < 1 or not path.is_file():
        raise ValueError("Missing local export")
    events = []
    for event in JsonlEventStore(path).read_all():
        expected = event.get("expected_revision")
        if event.get("project_id") != project or type(expected) is not int or expected < 0:
            raise ValueError("Invalid export position")
        revision = expected + 1
        if revisions is None or revision in revisions:
            if revision > head:
                raise ValueError("Event beyond observed head")
            events.append((revision, event))
    if not events:
        raise ValueError("No matching events")
    return RegistrySync(root / "registry").enqueue(
        project, events, through_revision=head, synced_at=now() if synced_at is None else synced_at
    )


def drain(sync):
    """Never emit raw rejection details or event contents."""
    outcomes = sync.recover()
    rejected = sum(row["state"] == "rejected" for row in outcomes)
    return {
        "schema_version": "1.0",
        "source": "local_registry",
        "offline": False,
        "applied": len(outcomes) - rejected,
        "rejected": rejected,
    }


def recover(root):
    """One-shot alternative to the polling host, sharing its ownership lock."""
    root.mkdir(parents=True, exist_ok=True)
    with exclusive(root):
        if health(root)["offline"]:
            return {
                "schema_version": "1.0",
                "source": "local_registry",
                "offline": True,
                "applied": 0,
                "rejected": 0,
            }
        return drain(RegistrySync(root / "registry"))
