"""Replay one contiguous Project Ownership Event prefix."""

from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from ..enums import EventType
from .supervised import supervised_reviews


@dataclass(frozen=True)
class Start:
    lease_id: str
    assignment_id: str
    session_id: str
    acquired_at: str


def text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def project_usage(project, events, snapshots):
    sessions: dict[str, set[tuple[str, str]]] = defaultdict(set)
    bindings: dict[str, set[tuple[str, str, str, str]]] = defaultdict(set)
    starts: dict[str, Start] = {}
    ambiguous: set[str] = set()
    released: set[str] = set()
    findings: list[dict] = []

    def finding(code, **details):
        findings.append({"code": code, "project_id": project, **details})

    pending, confirmed = supervised_reviews(events)
    for key in sorted(pending):
        finding("assignment_review", assignment_id=key)

    for event in events:
        kind = event["event_type"]
        aggregate = event["aggregate_type"]
        key = event["aggregate_id"]
        payload = event["payload"]
        if kind == EventType.SESSION_REGISTERED and aggregate == "session":
            account, agent = payload.get("account_id"), payload.get("agent_id")
            if text(account) and text(agent) and payload.get("session_id", key) == key:
                sessions[key].add((account, agent))
            else:
                finding("invalid_session_binding", event_id=event["event_id"])
        elif kind == EventType.ASSIGNMENT_STARTED:
            lease, session = payload.get("lease_id"), payload.get("session_id")
            if aggregate != "assignment" or not text(lease) or not text(session):
                finding("invalid_start", event_id=event["event_id"])
                continue
            start = Start(lease, key, session, event["occurred_at"])
            previous = starts.setdefault(lease, start)
            if (previous.assignment_id, previous.session_id) != (key, session):
                ambiguous.add(lease)
                finding("conflicting_start", event_id=event["event_id"], lease_id=lease)
            elif lease in released:
                finding("reused_lease_id", event_id=event["event_id"], lease_id=lease)
        elif kind == EventType.LEASE_RELEASED:
            if event["event_id"] in confirmed:
                # No supervised receipt may release a separately started lease.
                continue
            assignment = payload.get("assignment_id")
            supervised = (
                text(assignment)
                and assignment in pending
                and (
                    event["idempotency_key"] == f"lease.released:{assignment}"
                    or key in (f"delivery-{assignment}", f"handoff-{assignment}")
                )
            )
            start = starts.get(key) if aggregate == "execution_lease" else None
            if (
                not supervised
                and start is not None
                and key not in ambiguous
                and payload.get("assignment_id") == start.assignment_id
                and payload.get("stopped_session", start.session_id) == start.session_id
                and payload.get("from_session_id", start.session_id) == start.session_id
                and text(payload.get("reason"))
            ):
                released.add(key)
            else:
                finding("unmatched_release", event_id=event["event_id"], lease_id=key)

    for snapshot in snapshots:
        for lease in snapshot:
            bindings[lease["lease_id"]].add(
                (
                    lease["assignment_id"],
                    lease["session_id"],
                    lease["account_id"],
                    lease["agent_id"],
                )
            )

    usage = []
    by_account: dict[str, list[str]] = defaultdict(list)
    for key, start in sorted(starts.items()):
        if key in released:
            continue
        event_bindings = sessions[start.session_id]
        lease_bindings = bindings[key]
        snapshot_bindings = {
            (account, agent)
            for assignment, session, account, agent in lease_bindings
            if (assignment, session) == (start.assignment_id, start.session_id)
        }
        if len(lease_bindings) > 1 or (
            lease_bindings and (not snapshot_bindings or event_bindings - snapshot_bindings)
        ):
            finding("conflicting_snapshot_binding", lease_id=key)
        identities = event_bindings | snapshot_bindings
        if not identities:
            finding("unresolved_start", lease_id=key, assignment_id=start.assignment_id)
            continue
        if len(identities) > 1:
            finding("ambiguous_lease_identity", lease_id=key, assignment_id=start.assignment_id)
        # Retain the lease for each observed account until an explicit release.
        agents = {}
        for account, agent in [*sorted(event_bindings), *sorted(snapshot_bindings)]:
            agents.setdefault(account, agent)
        for account, agent in sorted(agents.items()):
            usage.append(
                {
                    "project_id": project,
                    "account_id": account,
                    "agent_id": agent,
                    "assignment_id": start.assignment_id,
                    "session_id": start.session_id,
                    "lease_id": key,
                    "acquired_at": start.acquired_at,
                }
            )
            by_account[account].append(key)
    for account, leases in sorted(by_account.items()):
        if len(leases) > 1:
            finding("multiple_active_leases", account_id=account, lease_ids=leases)

    return usage, findings
