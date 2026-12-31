"""Multi-Agent Development Kit core protocol package."""

from .engine import ProtocolEngine
from .enums import AccountStatus, AssignmentStatus, LeaderWorkerMode, MembershipStatus, SessionStatus
from .errors import ConflictError, InvalidTransition, MadkError, PolicyViolation
from .github_adapter import GitHubProjectAdapter
from .github_client import GitHubApiError, GitHubClient, GitHubConflictError

__all__ = [
    "AccountStatus",
    "AssignmentStatus",
    "ConflictError",
    "GitHubApiError",
    "GitHubClient",
    "GitHubConflictError",
    "GitHubProjectAdapter",
    "InvalidTransition",
    "LeaderWorkerMode",
    "MadkError",
    "MembershipStatus",
    "PolicyViolation",
    "ProtocolEngine",
    "SessionStatus",
]

__version__ = "1.0.0rc1"
