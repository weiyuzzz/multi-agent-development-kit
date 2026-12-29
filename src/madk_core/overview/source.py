"""One fixed private repository per launcher. No browser-supplied paths or tokens."""

from datetime import UTC, datetime
from threading import Lock
from time import monotonic, time

from ..heartbeat import unix_utc
from ..monitoring.host import host_fields
from ..worker_host.store import HostControl, StateStore
from .business import business_status
from .evidence import handoff_comments
from .github import SnapshotClient, github_snapshot
from .trace import trace


class ProjectSource:
    def __init__(
        self,
        repository,
        token,
        host_state_dir=None,
        *,
        business_repository=None,
        heartbeat_dir=None,
        session_links=None,
        management=None,
    ):
        self.management = management
        self.heartbeat_dir = heartbeat_dir
        self.session_links = session_links
        self.business_repository = business_repository
        self.host_state_dir = host_state_dir
        self.repository = repository
        self.client = SnapshotClient(token)
        self.lock = Lock()
        self.previous = None
        self.handoffs = {}
        self.next_check = 0
        self.failed = False

    def __call__(self):
        with self.lock:
            if monotonic() >= self.next_check:
                self.failed = True
                try:
                    handoffs = self.handoffs.copy()
                    data = github_snapshot(self.client, self.repository, self.previous, handoffs)
                    if self.management:
                        self.accounts = self.management.authorize(data)
                    # Business HEAD and checks change independently of the project commit.
                    self.business = business_status(
                        self.client, self.business_repository, data.get("repositories", [])
                    )
                    self.comments = handoff_comments(self.client, self.business, handoffs)
                    self.handoffs = handoffs
                    self.previous = data
                    self.checked_at = datetime.now(UTC)
                    self.failed = False
                finally:
                    self.next_check = monotonic() + 25
            if self.failed:
                raise RuntimeError("Project unavailable")
            result = dict(self.previous, checked_at=self.checked_at.isoformat())
            result.pop("repositories", None)
            result["business"] = self.business
            if self.comments:
                result["assignments"] = [
                    dict(row, evidence=row["evidence"] | self.comments[row["assignment_id"]])
                    if row["assignment_id"] in self.comments else row
                    for row in result["assignments"]
                ]
            counts = result.pop("activity")
            if counts is not None:
                end = int(self.checked_at.timestamp() // 60)
                result["activity"] = [counts.get(i, 0) for i in range(end - 59, end + 1)]
            if self.host_state_dir is not None:
                result = with_local_hosts(result, self.host_state_dir)
            if self.heartbeat_dir is not None:
                from .heartbeat import with_reports

                result = with_reports(result, self.heartbeat_dir)
            if self.management:
                self.management.project(result, self.accounts)
            if "sessions" in result and "assignments" in result:
                result["trace"] = trace(result, self.repository, self.session_links)
            return result

    def apply(self, confirm):
        try:
            return self.management.apply(confirm)
        finally:
            with self.lock:
                self.next_check = 0


def with_local_hosts(snapshot, directory):
    """Re-sample on each read, including when the Git revision did not change."""
    store = StateStore(directory, read_only=True)
    workers = []
    for row in snapshot["workers"]:
        status = HostControl(store, snapshot["project_id"], row["agent_id"]).status()
        if status["heartbeat_at"] is not None:
            # HostControl samples Unix seconds. On Windows datetime.now() can
            # truncate the same clock tick one microsecond below unix_utc().
            fields = host_fields(dict(row, host=status), unix_utc(time()))
            # Never return Host task identities, paths or receipts.
            row = dict(
                row,
                heartbeat_source="local",
                heartbeat_observed_at=fields["host"]["observed_at"],
                stale_after_seconds=fields["host"]["stale_after_seconds"],
                **{k: fields[k] for k in ("availability", "heartbeat_at", "freshness")},
            )
        workers.append(row)
    return dict(snapshot, workers=workers)
