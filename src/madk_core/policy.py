"""Pure policy checks shared by Leader, Worker and administration adapters."""

from __future__ import annotations

from collections.abc import Iterable

from .enums import AccountStatus, AssignmentStatus, MembershipStatus, SessionStatus
from .errors import PolicyViolation
from .models import Account, Assignment, ProjectAgent, Session

ALLOWED_FIBONACCI_POINTS = {1, 2, 3, 5, 8, 13}


def ensure_points(points: int) -> None:
    if points not in ALLOWED_FIBONACCI_POINTS:
        raise PolicyViolation(f"Points must be one of {sorted(ALLOWED_FIBONACCI_POINTS)}")


def ensure_account_can_start(account: Account) -> None:
    if account.status is not AccountStatus.ACTIVE:
        raise PolicyViolation(f"Account {account.account_id} is {account.status}; new work is blocked")


def ensure_member_can_start(member: ProjectAgent) -> None:
    if member.status is not MembershipStatus.ENABLED:
        raise PolicyViolation(f"Project member {member.agent_id} is {member.status}; new work is blocked")


def ensure_session_can_execute(session: Session) -> None:
    if session.status is not SessionStatus.ACTIVE:
        raise PolicyViolation(f"Session {session.session_id} must be active to execute work")


def ensure_single_active_per_worker(
    assignments: Iterable[Assignment], *, project_id: str, agent_id: str
) -> None:
    active = [
        item
        for item in assignments
        if item.project_id == project_id
        and item.agent_id == agent_id
        and item.status is AssignmentStatus.ACTIVE
    ]
    if active:
        raise PolicyViolation(f"Agent {agent_id} already has an Active assignment")


def ensure_single_active_per_account_in_project(
    assignments: Iterable[Assignment], *, project_id: str, account_id: str
) -> None:
    """Prevent one platform account from executing two tasks in the same project."""
    active = [
        item
        for item in assignments
        if item.project_id == project_id
        and item.account_id == account_id
        and item.status is AssignmentStatus.ACTIVE
    ]
    if active:
        raise PolicyViolation(
            f"Account {account_id} already has an Active assignment in project {project_id}"
        )


def ensure_one_reserved_per_worker(
    assignments: Iterable[Assignment], *, project_id: str, agent_id: str
) -> None:
    reserved = [
        item
        for item in assignments
        if item.project_id == project_id
        and item.agent_id == agent_id
        and item.status is AssignmentStatus.RESERVED
    ]
    if reserved:
        raise PolicyViolation(f"Agent {agent_id} already has a Reserved assignment")
