"""Offline #70 fixture import. Only the separate github-check command uses the network."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from madk_core.registry_sync import RegistrySync
from madk_core.sync_host.registry import queue_export, recover
from madk_core.sync_host.store import control

FILES = Path(__file__).resolve().parents[1] / "registry-sync/fixtures"
INITIAL = "2026-02-01T10:10:00Z"
FINAL = "2026-02-01T10:20:00Z"


def stage(root, project, head, timestamp, revisions=None):
    queue_export(
        root,
        project,
        FILES / f"{project}.jsonl",
        head=head,
        synced_at=timestamp,
        revisions=revisions,
    )


def view(root, project):
    return RegistrySync(root / "registry").report(project, generated_at=FINAL)


def describe(label, report):
    print(
        label,
        json.dumps(
            {
                "project": report["project_id"],
                "sync": report["sync"],
                "members": [m["agent_id"] for m in report["members"]],
                "quotas": [
                    {k: q[k] for k in ("account_id", "unit", "value", "observed_at", "received_at")}
                    for q in report["quotas"]
                ],
                "leases": [a["lease_id"] for a in report["usage"]["active_usage"]],
            }
        ),
    )


def demo(root):
    stage(root, "alpha", 4, INITIAL, range(1, 5))
    stage(root, "beta", 7, INITIAL)
    initial = recover(root)
    assert initial["applied"] == 2
    describe("initial", view(root, "alpha"))
    describe("initial", view(root, "beta"))
    RegistrySync(root / "registry").enqueue_unavailable("alpha")
    recover(root)
    describe("source offline", view(root, "alpha"))
    control(root, "offline")
    stage(root, "alpha", 7, FINAL, {6, 7})
    print("local delivery paused", json.dumps(recover(root)))
    control(root, "online")
    recover(root)
    describe("missing revision 5", view(root, "alpha"))
    stage(root, "alpha", 7, FINAL, {5})
    recover(root)
    completed = view(root, "alpha")
    describe("restored", completed)
    stage(root, "alpha", 7, FINAL)
    recover(root)
    assert view(root, "alpha") == completed
    print("Duplicate replay preserved the project view.")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="madk-registry-") as work:
        demo(Path(work))
