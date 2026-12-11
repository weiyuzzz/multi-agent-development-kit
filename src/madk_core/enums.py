"""Canonical MADK protocol states."""

from enum import StrEnum


class LeaderWorkerMode(StrEnum):
    MANAGER_ONLY = "manager_only"
    MANAGER_AND_WORKER_PAUSED_MANAGEMENT = "manager_and_worker_paused_management"
    MANAGER_AND_WORKER_LIMITED = "manager_and_worker_limited"


class AccountStatus(StrEnum):
    ACTIVE = "active"
    SUSPENDING = "suspending"
    SUSPENDED = "suspended"
    REMOVED = "removed"


class MembershipStatus(StrEnum):
    ENABLED = "enabled"
    DISABLED = "disabled"
    RETIRING = "retiring"
    REMOVED = "removed"


class SessionStatus(StrEnum):
    CREATED = "created"
    ACTIVE = "active"
    WAITING_INPUT = "waiting_input"
    ENDED = "ended"
    UNKNOWN = "unknown"


class AssignmentStatus(StrEnum):
    READY = "ready"
    RESERVED = "reserved"
    ACTIVE = "active"
    BLOCKED = "blocked"
    HANDED_OFF = "handed_off"
    SUPERSEDED = "superseded"
    IN_REVIEW = "in_review"
    REWORK_QUEUED = "rework_queued"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class LeaseStatus(StrEnum):
    HELD = "held"
    RELEASE_REQUESTED = "release_requested"
    RELEASED = "released"


class EventType(StrEnum):
    ACCOUNT_CREATED = "account.created"
    ACCOUNT_SUSPENSION_REQUESTED = "account.suspension_requested"
    ACCOUNT_SUSPENDED = "account.suspended"
    ACCOUNT_RESTORED = "account.restored"
    ACCOUNT_REMOVED = "account.removed"
    LEADER_WORKER_AUTHORIZED = "leader.worker_authorized"
    LEADER_CHANGED = "leader.changed"
    MEMBERSHIP_ADDED = "membership.added"
    MEMBERSHIP_ENABLED = "membership.enabled"
    MEMBERSHIP_DISABLED = "membership.disabled"
    MEMBERSHIP_RETIRING = "membership.retiring"
    MEMBERSHIP_REMOVED = "membership.removed"
    SESSION_REGISTERED = "session.registered"
    SESSION_STATUS_CHANGED = "session.status_changed"
    ASSIGNMENT_CREATED = "assignment.created"
    ASSIGNMENT_RESERVED = "assignment.reserved"
    ASSIGNMENT_STARTED = "assignment.started"
    ASSIGNMENT_HANDED_OFF = "assignment.handed_off"
    ASSIGNMENT_CANCELLED = "assignment.cancelled"
    ASSIGNMENT_PR_CREATED = "assignment.pr_created"
    ASSIGNMENT_REWORK_QUEUED = "assignment.rework_queued"
    ASSIGNMENT_REWORK_STARTED = "assignment.rework_started"
    ASSIGNMENT_COMPLETED = "assignment.completed"
    LEASE_RELEASED = "lease.released"
    QUOTA_OBSERVED = "quota.observed"
