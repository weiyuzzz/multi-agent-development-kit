"""Small, dependency-free domain models for MADK."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from .enums import (
    AccountStatus,
    AssignmentStatus,
    LeaseStatus,
    LeaderWorkerMode,
    MembershipStatus,
    SessionStatus,
)
from .errors import PolicyViolation


def acceptance_checklist(packet: dict, passed=()) -> list[dict]:
    """Position is stable within one immutable packet, even for duplicate descriptions."""
    selected = set(passed)
    rows = [
        {"id": f"ac-{i}", "description": text, "passes": f"ac-{i}" in selected}
        for i, text in enumerate(packet["acceptance_criteria"], 1)
    ]
    if selected.difference(row["id"] for row in rows):
        raise PolicyViolation("Unknown acceptance ID. Use IDs from this assignment.")
    return rows


def validate_checklist(rows, packet=None):
    if not isinstance(rows, list) or not rows:
        raise PolicyViolation("Expected a non-empty acceptance_checklist array")
    for i, row in enumerate(rows, 1):
        if (
            not isinstance(row, dict)
            or set(row) != {"id", "description", "passes"}
            or row["id"] != f"ac-{i}"
            or not isinstance(row["description"], str)
            or not row["description"].strip()
            or type(row["passes"]) is not bool
        ):
            raise PolicyViolation(f"Invalid acceptance_checklist item {i}. Only edit passes as a boolean.")
    if packet is not None:
        expected = acceptance_checklist(packet, [r["id"] for r in rows if r["passes"]])
        if rows != expected:
            raise PolicyViolation("Restore acceptance_checklist from the original Packet. Only passes may change.")


def validate_handoff_notes(report):
    for key in ("next_steps", "known_pitfalls"):
        values = report.get(key, [])
        if not isinstance(values, list) or any(not isinstance(v, str) or not v.strip() for v in values):
            raise PolicyViolation(f"{key} must be an array of non-empty strings")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:12]}"


@dataclass(slots=True)
class ProjectRuntime:
    project_id: str
    leader_agent_id: str
    leader_worker_mode: LeaderWorkerMode = LeaderWorkerMode.MANAGER_ONLY
    worker_authorized_by: str | None = None
    worker_authorized_at: str | None = None


@dataclass(slots=True)
class Account:
    account_id: str
    platform: str
    username: str
    platform_account_id: str
    status: AccountStatus = AccountStatus.ACTIVE


@dataclass(slots=True)
class ProjectAgent:
    project_id: str
    agent_id: str
    account_id: str
    display_name: str
    status: MembershipStatus = MembershipStatus.ENABLED


@dataclass(slots=True)
class Session:
    session_id: str
    project_id: str
    agent_id: str
    account_id: str
    status: SessionStatus = SessionStatus.CREATED
    last_reported_at: str = field(default_factory=utc_now)


@dataclass(slots=True)
class Assignment:
    assignment_id: str
    project_id: str
    issue_ref: str
    agent_id: str
    account_id: str
    session_id: str
    status: AssignmentStatus = AssignmentStatus.READY
    points: int = 1
    branch: str | None = None
    pr_url: str | None = None
    parent_assignment_id: str | None = None
    reserved_session_id: str | None = None
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)
    acceptance_criteria: tuple[str, ...] = ()

    @property
    def acceptance_checklist(self):
        return acceptance_checklist({"acceptance_criteria": self.acceptance_criteria})


@dataclass(slots=True)
class ExecutionLease:
    lease_id: str
    assignment_id: str
    project_id: str
    account_id: str
    agent_id: str
    session_id: str
    status: LeaseStatus = LeaseStatus.HELD
    acquired_at: str = field(default_factory=utc_now)
    released_at: str | None = None
    release_reason: str | None = None


@dataclass(slots=True)
class QuotaObservation:
    observation_id: str
    account_id: str
    project_id: str
    session_id: str
    observed_at: str
    received_at: str
    remaining_percent: float | None
    confidence: str
    source: str


@dataclass(slots=True)
class HandoffReport:
    handoff_id: str
    assignment_id: str
    project_id: str
    issue_ref: str
    from_session_id: str
    checkpoint_commit: str
    checkpoint_pushed: bool
    completed: list[str]
    remaining: list[str]
    changed_files: list[str]
    tests_run: list[dict[str, Any]]
    blockers: list[str]
    created_at: str = field(default_factory=utc_now)
    next_steps: list[str] = field(default_factory=list)
    known_pitfalls: list[str] = field(default_factory=list)
    acceptance_checklist: list[dict] = field(default_factory=list)

    def __post_init__(self):
        validate_handoff_notes({"next_steps": self.next_steps, "known_pitfalls": self.known_pitfalls})


@dataclass(slots=True)
class OwnershipEvent:
    event_id: str
    event_type: str
    project_id: str
    aggregate_type: str
    aggregate_id: str
    actor_id: str
    occurred_at: str
    recorded_at: str
    idempotency_key: str
    expected_revision: int | None
    payload: dict[str, Any] = field(default_factory=dict)
    schema_version: str = "1.0"

    @classmethod
    def create(
        cls,
        *,
        event_type: str,
        project_id: str,
        aggregate_type: str,
        aggregate_id: str,
        actor_id: str,
        payload: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
        expected_revision: int | None = None,
        occurred_at: str | None = None,
    ) -> "OwnershipEvent":
        now = utc_now()
        return cls(
            event_id=new_id("evt"),
            event_type=event_type,
            project_id=project_id,
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            actor_id=actor_id,
            occurred_at=occurred_at or now,
            recorded_at=now,
            idempotency_key=idempotency_key or new_id("idem"),
            expected_revision=expected_revision,
            payload=payload or {},
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
