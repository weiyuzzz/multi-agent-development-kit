import pytest

from madk_core.enums import AssignmentStatus
from madk_core.errors import PolicyViolation
from madk_core.models import Assignment
from madk_core.policy import (
    ensure_one_reserved_per_worker,
    ensure_single_active_per_account_in_project,
    ensure_single_active_per_worker,
)


def test_active_exclusion_by_worker_and_account_is_project_local():
    active = Assignment("a", "p", "#1", "worker", "shared", "s", AssignmentStatus.ACTIVE)
    with pytest.raises(PolicyViolation, match="Account shared"):
        ensure_single_active_per_account_in_project([active], project_id="p", account_id="shared")
    with pytest.raises(PolicyViolation, match="Agent worker"):
        ensure_single_active_per_worker([active], project_id="p", agent_id="worker")
    ensure_single_active_per_worker([active], project_id="other", agent_id="worker")
    ensure_single_active_per_account_in_project([active], project_id="other", account_id="shared")
    ensure_one_reserved_per_worker([active], project_id="p", agent_id="worker")


def test_reservation_blocks_only_same_worker_reservation_in_project():
    reserved = Assignment("r", "p", "#2", "w", "shared", "s", AssignmentStatus.RESERVED)
    with pytest.raises(PolicyViolation, match="Reserved"):
        ensure_one_reserved_per_worker([reserved], project_id="p", agent_id="w")
    ensure_one_reserved_per_worker([reserved], project_id="p", agent_id="other")
    ensure_one_reserved_per_worker([reserved], project_id="other", agent_id="w")
    ensure_single_active_per_worker([reserved], project_id="p", agent_id="w")
    ensure_single_active_per_account_in_project([reserved], project_id="p", account_id="shared")
