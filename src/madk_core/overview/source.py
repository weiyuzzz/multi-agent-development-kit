"""One fixed private repository per launcher. No browser-supplied paths or tokens."""

from datetime import UTC, datetime
from threading import Lock
from time import monotonic

from ..monitoring.host import host_fields
from ..worker_host.store import HostControl, StateStore
from .github import SnapshotClient, github_snapshot


class ProjectSource:
    def __init__(self, repository, token, host_state_dir=None):
        self.host_state_dir = host_state_dir
        self.repository = repository
        self.client = SnapshotClient(token)
        self.lock = Lock()
        self.previous = None
        self.next_check = 0
        self.failed = False

    def __call__(self):
        with self.lock:
            if monotonic() >= self.next_check:
                self.failed = True
                try:
                    data = github_snapshot(self.client, self.repository, self.previous)
                    self.previous = data
                    self.checked_at = datetime.now(UTC)
                    self.failed = False
                finally:
                    self.next_check = monotonic() + 25
            if self.failed:
                raise RuntimeError("Project unavailable")
            result = dict(self.previous, checked_at=self.checked_at.isoformat())
            counts = result.pop("activity")
            if counts is not None:
                end = int(self.checked_at.timestamp() // 60)
                result["activity"] = [counts.get(i, 0) for i in range(end - 59, end + 1)]
            if self.host_state_dir is None:
                return result
            return with_local_hosts(result, self.host_state_dir)


def with_local_hosts(snapshot, directory):
    """Re-sample on each read, including when the Git revision did not change."""
    store = StateStore(directory, read_only=True)
    workers = []
    for row in snapshot["workers"]:
        status = HostControl(store, snapshot["project_id"], row["agent_id"]).status()
        if status["heartbeat_at"] is not None:
            fields = host_fields(dict(row, host=status), datetime.now(UTC))
            # Never return Host task identities, paths or receipts.
            row = dict(row, **{k: fields[k] for k in ("availability", "heartbeat_at", "freshness")})
        workers.append(row)
    return dict(snapshot, workers=workers)
