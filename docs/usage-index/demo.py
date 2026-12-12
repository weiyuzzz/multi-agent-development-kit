"""Replay two synthetic MADK project streams and compare resume with a full rebuild."""

from pathlib import Path
from tempfile import TemporaryDirectory

from madk_core.enums import EventType
from madk_core.models import OwnershipEvent
from madk_core.usage_index import UsageIndex

TIMESTAMP = "2026-01-01T00:00:00Z"


def event(project, revision, kind, aggregate, key, **payload):
    return (
        revision,
        OwnershipEvent(
            event_id=f"event-{revision}",
            event_type=kind,
            project_id=project,
            aggregate_type=aggregate,
            aggregate_id=key,
            actor_id="demo-leader",
            occurred_at=TIMESTAMP,
            recorded_at=TIMESTAMP,
            idempotency_key=f"key-{revision}",
            expected_revision=revision - 1,
            payload=payload,
        ).to_dict(),
    )


def show(index, label):
    report = index.report(generated_at=TIMESTAMP)
    print(
        label,
        "active",
        [(item["project_id"], item["lease_id"]) for item in report["usage"]["active_usage"]],
        "projects",
        [(item["project_id"], item["cursor"], item["status"]) for item in report["projects"]],
        "findings",
        [item["code"] for item in report["findings"]],
    )
    return report


def demo(root):
    alpha, beta = "alpha", "beta"
    a = [
        event(
            alpha,
            1,
            EventType.SESSION_REGISTERED,
            "session",
            "s1",
            account_id="shared",
            agent_id="worker-a",
        ),
        event(
            alpha,
            2,
            EventType.ASSIGNMENT_STARTED,
            "assignment",
            "a1",
            session_id="s1",
            lease_id="lease-1",
        ),
        event(alpha, 3, EventType.ASSIGNMENT_RESERVED, "assignment", "next", session_id="s1"),
        event(
            alpha,
            4,
            EventType.SESSION_REGISTERED,
            "session",
            "s2",
            account_id="shared",
            agent_id="worker-b",
        ),
        event(
            alpha,
            5,
            EventType.ASSIGNMENT_STARTED,
            "assignment",
            "a2",
            session_id="s2",
            lease_id="lease-2",
        ),
        event(alpha, 6, EventType.SESSION_STATUS_CHANGED, "session", "s1", status="unknown"),
        event(
            alpha,
            7,
            EventType.LEASE_RELEASED,
            "execution_lease",
            "lease-1",
            assignment_id="a1",
            reason="handoff",
        ),
    ]
    b = [
        event(
            beta,
            1,
            EventType.ASSIGNMENT_STARTED,
            "assignment",
            "b1",
            session_id="s1",
            lease_id="lease-1",
        ),
    ]
    snapshot = {
        "schema_version": "1.0",
        "project_id": beta,
        "revision": 1,
        "leases": [
            {
                "project_id": beta,
                "lease_id": "lease-1",
                "assignment_id": "b1",
                "session_id": "s1",
                "agent_id": "worker-c",
                "account_id": "shared",
                "status": "held",
            }
        ],
    }

    path = root / "resumed.sqlite3"
    index = UsageIndex(path)
    index.ingest(alpha, a[:3], through_revision=3, synced_at=TIMESTAMP)
    index.ingest(beta, b, through_revision=1, synced_at=TIMESTAMP, snapshot=snapshot)
    assert len(show(index, "cross-project parallel")["usage"]["active_usage"]) == 2
    index.ingest(alpha, a[4:], through_revision=7, synced_at=TIMESTAMP)
    index.mark_unavailable(alpha)
    assert len(show(index, "offline with pending release")["usage"]["active_usage"]) == 2

    index = UsageIndex(path)
    index.ingest(alpha, [a[2], a[3], a[4], a[5]], through_revision=7, synced_at=TIMESTAMP)
    final = show(index, "resumed after filling the gap")
    assert len(final["usage"]["active_usage"]) == 2

    conflict = UsageIndex(root / "conflict.sqlite3")
    conflict.ingest(alpha, a[:5], through_revision=5, synced_at=TIMESTAMP)
    assert (
        show(conflict, "same-project conflict")["findings"][0]["code"] == "multiple_active_leases"
    )

    rebuilt = UsageIndex(root / "rebuilt.sqlite3")
    rebuilt.ingest(beta, b, through_revision=1, synced_at=TIMESTAMP, snapshot=snapshot)
    rebuilt.ingest(alpha, reversed(a), through_revision=7, synced_at=TIMESTAMP)
    assert rebuilt.report(generated_at=TIMESTAMP) == final
    print("Full rebuild matches resumed report.")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="madk-usage-demo-") as directory:
        demo(Path(directory))
