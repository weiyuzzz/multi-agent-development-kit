"""Run the synthetic monitoring example without a server."""

import json

from . import query

NOW = "2026-01-01T12:00:00Z"
WORKER = {"project_id": "demo", "agent_id": "worker-a"}
LINK = dict(**WORKER, assignment_id="attempt-1", session_id="session-1")
SNAPSHOT = {
    "projects": [{"project_id": "demo"}],
    "workers": [
        dict(
            **WORKER,
            membership="enabled",
            assignment_id="attempt-1",
            availability="online",
            heartbeat_at="2026-01-01T11:59:00Z",
        )
    ],
    "assignments": [dict(**LINK, issue_ref="example/app#42", status="active", lease_status="held")],
    "sessions": [
        dict(
            **LINK,
            status="active",
            heartbeat_at="2026-01-01T11:55:00Z",
            control_status="pause_requested",
        )
    ],
}


def demo():
    for resource, key in [
        ("summary", None),
        ("workers", None),
        ("assignments", "attempt-1"),
        ("sessions", "session-1"),
        ("sessions", "absent"),
    ]:
        yield query(
            SNAPSHOT, "demo", resource, as_of=NOW, authorized_projects={"demo"}, detail_id=key
        )


if __name__ == "__main__":
    print(json.dumps(list(demo()), indent=2))
