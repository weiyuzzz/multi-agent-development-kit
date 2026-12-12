"""Show a synthetic two-project sync, including a hard exit after a UsageIndex commit."""

import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from madk_core.event_store import JsonlEventStore
from madk_core.registry_sync import PendingSyncError, RegistrySync
from madk_core.usage_index import UsageIndex

FIXTURES = Path(__file__).with_name("fixtures")
INITIAL = "2026-02-01T10:10:00Z"
FINAL = "2026-02-01T10:20:00Z"


def queue(sync, project, events, head, timestamp):
    sync.enqueue(project, events, through_revision=head, synced_at=timestamp)


def readings(view):
    return {row["unit"]: row["value"] for row in view["quotas"]}


def run_demo(root):
    alpha, beta = (
        list(enumerate(JsonlEventStore(FIXTURES / f"{project}.jsonl").read_all(), 1))
        for project in ("alpha", "beta")
    )
    original = root / "resumed"
    sync = RegistrySync(original)
    queue(sync, "alpha", alpha[:4], 4, INITIAL)
    queue(sync, "beta", beta, 7, INITIAL)
    sync.recover()
    initial = sync.report("alpha", generated_at=FINAL)
    assert readings(initial) == {"percent": 64, "tokens": 120}
    assert [member["account_id"] for member in initial["members"]] == ["shared-account"]
    assert all(lease["project_id"] == "alpha" for lease in initial["usage"]["active_usage"])
    print("initial: alpha uses 64 percent and 120 tokens, beta-only membership stays private")

    sync.enqueue_unavailable("alpha")
    sync.recover()
    offline = sync.report("alpha", generated_at=FINAL)
    assert offline["sync"]["status"] == "offline"
    assert offline["usage"]["active_usage"] == initial["usage"]["active_usage"]
    print("offline: cursor 4 and the held lease remain visible")

    queue(sync, "alpha", alpha[5:], 7, FINAL)
    crash = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), "--interrupt-recovery", str(original)],
        check=False,
        timeout=15,
    )
    assert crash.returncode == 73
    sync = RegistrySync(original)
    try:
        sync.report("alpha", generated_at=FINAL)
    except PendingSyncError:
        print("crash: reports wait until the interrupted job is recovered")
    else:
        raise AssertionError("Expected the incomplete two-database write to block reporting")

    assert len(sync.recover()) == 1
    gap = sync.report("alpha", generated_at=FINAL)
    assert (gap["sync"]["cursor"], gap["sync"]["status"]) == (4, "gap")
    assert readings(gap)["percent"] == 64
    print("recovered: revision 5 is missing, so later quota reports remain pending")

    queue(sync, "alpha", [alpha[4], alpha[3], alpha[6]], 7, FINAL)
    sync.recover()
    recovered = sync.report("alpha", generated_at=FINAL)
    assert recovered["sync"]["cursor"] == 7
    assert readings(recovered) == {"percent": None, "tokens": 120}
    assert len(recovered["usage"]["active_usage"]) == 1
    print("gap filled: quota is unknown, and the lease is still held")

    rebuilt = RegistrySync(root / "rebuilt")
    queue(rebuilt, "alpha", reversed(alpha), 7, FINAL)
    queue(rebuilt, "beta", beta, 7, INITIAL)
    rebuilt.recover()
    for project in ("alpha", "beta"):
        assert rebuilt.report(project, generated_at=FINAL) == sync.report(
            project, generated_at=FINAL
        )
    print("full rebuild matches both resumed project views")


def interrupt_recovery(root):
    ingest = UsageIndex.ingest

    def interrupted(self, *args, **kwargs):
        ingest(self, *args, **kwargs)
        os._exit(73)

    UsageIndex.ingest = interrupted
    RegistrySync(root).recover()
    raise AssertionError("No recovery job was queued")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--interrupt-recovery":
        interrupt_recovery(sys.argv[2])
    else:
        with TemporaryDirectory(prefix="madk-registry-sync-demo-") as directory:
            run_demo(Path(directory))
