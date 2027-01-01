"""In-memory reference state machine for core MADK execution rules.

This engine is intentionally adapter-free. GitHub, administration, and platform-specific
Session adapters should call these transitions rather than inventing their own.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict
from typing import Any

from .decisions import check_outcome, overlap
from .delivery import _validate as validate_report
from .delivery import require_clean
from .enums import (
    AccountStatus,
    AssignmentStatus,
    EventType,
    LeaderWorkerMode,
    LeaseStatus,
    MembershipStatus,
    SessionStatus,
)
from .errors import InvalidTransition, NotFoundError, PolicyViolation
from .issue_ref import validate_issue_ref
from .models import (
    Account,
    Assignment,
    ExecutionLease,
    HandoffReport,
    OwnershipEvent,
    ProjectAgent,
    ProjectRuntime,
    Session,
    acceptance_checklist,
    new_id,
    utc_now,
)
from .planning import require
from .policy import (
    ensure_account_can_start,
    ensure_member_can_start,
    ensure_one_reserved_per_worker,
    ensure_points,
    ensure_session_can_execute,
    ensure_single_active_per_account_in_project,
    ensure_single_active_per_worker,
)

# Persisted audit identity from earlier versions. It grants no permission.
_ADMIN_ACTOR = "web-admin"


class ProtocolEngine:
    """Validates and applies MADK state transitions in one process."""

    def __init__(self) -> None:
        self.accounts: dict[str, Account] = {}
        self.projects: dict[str, ProjectRuntime] = {}
        self.memberships: dict[tuple[str, str], ProjectAgent] = {}
        self.sessions: dict[str, Session] = {}
        self.assignments: dict[str, Assignment] = {}
        self.leases: dict[str, ExecutionLease] = {}
        self.handoffs: dict[str, HandoffReport] = {}
        self.events: list[OwnershipEvent] = []

        self._policies: dict[str, dict] = {}
        self._baseline: dict[str, str] = {}

    def bind_outcomes(self, config: dict, *, actor_id: str) -> None:
        """Bind an already approved snapshot. No repository writes or permission grants."""
        from .config import validate_project_config

        project = self._get_project(config["project_id"])
        require(actor_id == project.leader_agent_id == config["leader"]["agent_id"],
                "current Leader required")
        require("outcome_control" in config["policies"] and not validate_project_config(config),
                "invalid approved baseline")
        self._policies[project.project_id] = deepcopy(config["policies"])

    def _check_outcome(self, assignment, *, reserve=False, creating=False):
        policies = self._policies.get(assignment.project_id)
        if policies is None:
            return
        control = policies["outcome_control"]
        issue = assignment.issue_ref
        if not creating:
            require(self._baseline.get(assignment.assignment_id) == control["baseline"],
                    "stale assignment")
        state = check_outcome(
            policies, issue, assignment.agent_id, assignment.points,
            continuing_reservation=assignment.status is AssignmentStatus.RESERVED and not reserve,
        )
        others = [a for a in self.assignments.values() if a.project_id == assignment.project_id
                  and a.assignment_id != assignment.assignment_id]
        busy = [a for a in others if a.status in (AssignmentStatus.ACTIVE, AssignmentStatus.RESERVED)
                or any(lease.assignment_id == a.assignment_id and lease.status != LeaseStatus.RELEASED
                       for lease in self.leases.values())]
        require(reserve or sum(a.status != AssignmentStatus.RESERVED for a in busy) <
                control["concurrency"], "concurrency limit")
        for a in busy:
            require(a.issue_ref in control["tasks"] and not overlap(policies, issue, a.issue_ref),
                    "overlapping scope")
        rule = policies["dispatch"]["outcomes"][issue]
        approved = tuple(rule["acceptance_criteria"])
        if creating and not assignment.acceptance_criteria:
            assignment.acceptance_criteria = approved
        require(assignment.acceptance_criteria == approved, "acceptance criteria changed")
        prior = sum(a.points for a in others if a.issue_ref == issue)
        require(not prior or rule["split"] is not None, "missing split rationale")
        require(2 * (max(prior, rule["spent"], state["spent"]) + assignment.points)
                <= 3 * rule["budget"], "over budget")

    def _event(
        self,
        event_type: EventType | str,
        *,
        project_id: str,
        aggregate_type: str,
        aggregate_id: str,
        actor_id: str,
        payload: dict[str, Any] | None = None,
    ) -> None:
        self.events.append(
            OwnershipEvent.create(
                event_type=str(event_type),
                project_id=project_id,
                aggregate_type=aggregate_type,
                aggregate_id=aggregate_id,
                actor_id=actor_id,
                payload=payload,
            )
        )

    def register_project(
        self, project: ProjectRuntime, *, actor_id: str = _ADMIN_ACTOR
    ) -> None:
        if project.project_id in self.projects:
            raise PolicyViolation(f"Project {project.project_id} already exists")
        self.projects[project.project_id] = project

    def authorize_leader_as_worker(
        self,
        project_id: str,
        *,
        mode: LeaderWorkerMode,
        authorized_by: str,
    ) -> None:
        if not authorized_by.strip():
            raise PolicyViolation("Leader-as-Worker authorization must identify the approving user")
        project = self._get_project(project_id)
        if mode is LeaderWorkerMode.MANAGER_ONLY:
            project.leader_worker_mode = mode
            project.worker_authorized_by = None
            project.worker_authorized_at = None
        else:
            project.leader_worker_mode = mode
            project.worker_authorized_by = authorized_by
            project.worker_authorized_at = utc_now()
        self._event(
            EventType.LEADER_WORKER_AUTHORIZED,
            project_id=project_id,
            aggregate_type="project",
            aggregate_id=project_id,
            actor_id=authorized_by,
            payload={"leader_agent_id": project.leader_agent_id, "mode": mode.value},
        )

    def change_leader(
        self, project_id: str, *, new_leader_agent_id: str, actor_id: str
    ) -> None:
        """Record a Leader replacement; the calling adapter must authorize the admin."""
        project = self._get_project(project_id)
        old_leader = project.leader_agent_id
        project.leader_agent_id = new_leader_agent_id
        project.leader_worker_mode = LeaderWorkerMode.MANAGER_ONLY
        project.worker_authorized_by = None
        project.worker_authorized_at = None
        self._event(
            EventType.LEADER_CHANGED,
            project_id=project_id,
            aggregate_type="project",
            aggregate_id=project_id,
            actor_id=actor_id,
            payload={"previous_leader_agent_id": old_leader, "new_leader_agent_id": new_leader_agent_id},
        )

    def add_account(self, account: Account, *, actor_id: str = _ADMIN_ACTOR) -> None:
        if account.account_id in self.accounts:
            raise PolicyViolation(f"Account {account.account_id} already exists")
        self.accounts[account.account_id] = account
        self._event(
            EventType.ACCOUNT_CREATED,
            project_id="_global",
            aggregate_type="account",
            aggregate_id=account.account_id,
            actor_id=actor_id,
            payload={"platform": account.platform, "username": account.username},
        )

    def add_member(self, member: ProjectAgent, *, actor_id: str = _ADMIN_ACTOR) -> None:
        if member.account_id not in self.accounts:
            raise NotFoundError(f"Account {member.account_id} does not exist")
        if self.accounts[member.account_id].status is not AccountStatus.ACTIVE:
            raise PolicyViolation("Only an active global account can be added to a project")
        key = (member.project_id, member.agent_id)
        if key in self.memberships:
            raise PolicyViolation(f"Project agent {member.agent_id} already exists in {member.project_id}")
        self.memberships[key] = member
        self._event(
            EventType.MEMBERSHIP_ADDED,
            project_id=member.project_id,
            aggregate_type="project_agent",
            aggregate_id=member.agent_id,
            actor_id=actor_id,
            payload={"account_id": member.account_id},
        )

    def register_session(self, session: Session, *, actor_id: str) -> None:
        key = (session.project_id, session.agent_id)
        if key not in self.memberships:
            raise NotFoundError(f"Project agent {session.agent_id} is not a member of {session.project_id}")
        member = self.memberships[key]
        if member.account_id != session.account_id:
            raise PolicyViolation("Session account does not match the project agent account")
        if session.session_id in self.sessions:
            raise PolicyViolation(f"Session {session.session_id} already exists")
        self.sessions[session.session_id] = session
        self._event(
            EventType.SESSION_REGISTERED,
            project_id=session.project_id,
            aggregate_type="session",
            aggregate_id=session.session_id,
            actor_id=actor_id,
            payload={"agent_id": session.agent_id, "account_id": session.account_id},
        )

    def set_session_status(
        self, session_id: str, status: SessionStatus, *, actor_id: str
    ) -> None:
        session = self._get_session(session_id)
        if session.status is SessionStatus.ENDED and status is not SessionStatus.ENDED:
            raise InvalidTransition("An ended Session cannot be reactivated; register a new Session")
        session.status = status
        session.last_reported_at = utc_now()
        self._event(
            EventType.SESSION_STATUS_CHANGED,
            project_id=session.project_id,
            aggregate_type="session",
            aggregate_id=session_id,
            actor_id=actor_id,
            payload={"status": status.value},
        )

    def create_assignment(
        self,
        *,
        project_id: str,
        issue_ref: str,
        agent_id: str,
        session_id: str,
        points: int,
        actor_id: str,
        parent_assignment_id: str | None = None,
        acceptance_criteria: list[str] | None = None,
    ) -> Assignment:
        ensure_points(points)
        if acceptance_criteria is not None and (
            not isinstance(acceptance_criteria, list) or not acceptance_criteria
            or any(not isinstance(c, str) or not c.strip() for c in acceptance_criteria)
        ):
            raise PolicyViolation("Expected non-empty acceptance criteria")
        validate_issue_ref(issue_ref)
        project = self._get_project(project_id)
        if agent_id == project.leader_agent_id and project.leader_worker_mode is LeaderWorkerMode.MANAGER_ONLY:
            raise PolicyViolation("Leader cannot take a Worker assignment without explicit user authorization")
        if agent_id == project.leader_agent_id and not project.worker_authorized_by:
            raise PolicyViolation("Leader-as-Worker mode requires an explicit user authorization record")
        session = self._get_session(session_id)
        if session.project_id != project_id or session.agent_id != agent_id:
            raise PolicyViolation("Assignment project/agent does not match the registered Session")
        member = self._get_member(project_id, agent_id)
        ensure_account_can_start(self._get_account(member.account_id))
        ensure_member_can_start(member)
        assignment = Assignment(
            assignment_id=new_id("asg"),
            project_id=project_id,
            issue_ref=issue_ref,
            agent_id=agent_id,
            account_id=member.account_id,
            session_id=session_id,
            points=points,
            parent_assignment_id=parent_assignment_id,
            acceptance_criteria=tuple(acceptance_criteria or ()),
        )
        require(actor_id == project.leader_agent_id, "current Leader required")
        if project_id in self._policies:
            self._check_outcome(assignment, creating=True, reserve=True)
            self._baseline[assignment.assignment_id] = self._policies[project_id]["outcome_control"]["baseline"]
        self.assignments[assignment.assignment_id] = assignment
        self._event(
            EventType.ASSIGNMENT_CREATED,
            project_id=project_id,
            aggregate_type="assignment",
            aggregate_id=assignment.assignment_id,
            actor_id=actor_id,
            payload={"issue_ref": issue_ref, "points": points, "agent_id": agent_id},
        )
        return assignment

    def reserve_assignment(self, assignment_id: str, *, actor_id: str, leader_reviewing_pr: bool = False) -> None:
        assignment = self._get_assignment(assignment_id)
        require(actor_id == self._get_project(assignment.project_id).leader_agent_id,
                "only the current Leader can reserve")
        if assignment.status is not AssignmentStatus.READY:
            raise InvalidTransition("Only a Ready assignment can be Reserved")
        if leader_reviewing_pr:
            raise PolicyViolation("Leader is reviewing a PR and cannot issue a new delegation")
        account = self._get_account(assignment.account_id)
        member = self._get_member(assignment.project_id, assignment.agent_id)
        session = self._get_session(assignment.session_id)
        ensure_account_can_start(account)
        ensure_member_can_start(member)
        ensure_session_can_execute(session)
        ensure_one_reserved_per_worker(
            self.assignments.values(), project_id=assignment.project_id, agent_id=assignment.agent_id
        )
        self._check_outcome(assignment, reserve=True)
        assignment.status = AssignmentStatus.RESERVED
        assignment.reserved_session_id = assignment.session_id
        assignment.updated_at = utc_now()
        self._event(
            EventType.ASSIGNMENT_RESERVED,
            project_id=assignment.project_id,
            aggregate_type="assignment",
            aggregate_id=assignment_id,
            actor_id=actor_id,
            payload={"session_id": assignment.session_id},
        )

    def start_assignment(
        self,
        assignment_id: str,
        *,
        actor_id: str,
        dependencies_met: bool = True,
        leader_reviewing_pr: bool = False,
    ) -> ExecutionLease:
        assignment = self._get_assignment(assignment_id)
        leader = self._get_project(assignment.project_id).leader_agent_id
        require(actor_id in (leader, assignment.agent_id), "Leader or assigned Worker required")
        if assignment.status not in {AssignmentStatus.READY, AssignmentStatus.RESERVED}:
            raise InvalidTransition(f"Cannot start assignment in state {assignment.status}")
        is_pre_authorized_reserved = assignment.status is AssignmentStatus.RESERVED
        control = self._policies.get(assignment.project_id, {}).get("outcome_control", {})
        if leader_reviewing_pr and not (
            is_pre_authorized_reserved and control.get("allow_reserved_during_review", True)
        ):
            raise PolicyViolation("Leader is reviewing a PR; only pre-authorized Reserved work may start")
        if not dependencies_met:
            raise PolicyViolation("Assignment dependencies are not satisfied")

        account = self._get_account(assignment.account_id)
        member = self._get_member(assignment.project_id, assignment.agent_id)
        session = self._get_session(assignment.session_id)
        ensure_account_can_start(account)
        ensure_member_can_start(member)
        ensure_session_can_execute(session)
        ensure_single_active_per_worker(
            self.assignments.values(), project_id=assignment.project_id, agent_id=assignment.agent_id
        )
        ensure_single_active_per_account_in_project(
            self.assignments.values(), project_id=assignment.project_id, account_id=assignment.account_id
        )

        if is_pre_authorized_reserved and assignment.reserved_session_id != assignment.session_id:
            raise PolicyViolation("Reserved work must resume in the Session that received authorization")

        require(not any(lease.project_id == assignment.project_id
                        for lease in self.get_active_leases_for_account(assignment.account_id)),
                "account has an unreleased lease")
        self._check_outcome(assignment)
        assignment.status = AssignmentStatus.ACTIVE
        assignment.updated_at = utc_now()
        lease = ExecutionLease(
            lease_id=new_id("lease"),
            assignment_id=assignment.assignment_id,
            project_id=assignment.project_id,
            account_id=assignment.account_id,
            agent_id=assignment.agent_id,
            session_id=assignment.session_id,
        )
        self.leases[lease.lease_id] = lease
        self._event(
            EventType.ASSIGNMENT_STARTED,
            project_id=assignment.project_id,
            aggregate_type="assignment",
            aggregate_id=assignment.assignment_id,
            actor_id=actor_id,
            payload={"session_id": assignment.session_id, "lease_id": lease.lease_id},
        )
        # A caller editing the returned snapshot must not release the engine's lease.
        return deepcopy(lease)

    def create_pr(self, assignment_id: str, *, pr_url: str, actor_id: str) -> None:
        assignment = self._get_assignment(assignment_id)
        if assignment.status is not AssignmentStatus.ACTIVE:
            raise InvalidTransition("Only an Active assignment can submit its first PR")
        if actor_id != assignment.agent_id or not pr_url.strip():
            raise PolicyViolation("Only the assigned Worker can record a PR")
        if assignment.pr_url:
            if assignment.pr_url == pr_url:
                return
            raise PolicyViolation("Resolve the pending PR before changing it")
        assignment.pr_url = pr_url
        assignment.updated_at = utc_now()
        self._event(
            EventType.ASSIGNMENT_PR_CREATED,
            project_id=assignment.project_id,
            aggregate_type="assignment",
            aggregate_id=assignment_id,
            actor_id=actor_id,
            payload={"pr_url": pr_url},
        )

    def confirm_delivery(
        self, assignment_id: str, *, actor_id: str, stopped_session: str,
        checkpoint: str, verified: dict[str, Any],
    ) -> None:
        """Project an authenticated release-delivery result into the reference engine.

        Only a trusted adapter may supply verified. Never use a Worker declaration.
        """
        task = self._get_assignment(assignment_id)
        if task.status is not AssignmentStatus.ACTIVE or not task.pr_url:
            raise InvalidTransition("Expected a pending PR")
        if actor_id != self.projects[task.project_id].leader_agent_id:
            raise PolicyViolation("Only the project Leader can confirm delivery")
        if self._get_session(task.session_id).status is SessionStatus.UNKNOWN:
            raise PolicyViolation("Resolve Unknown before release")
        report = verified.get("report")
        validate_report(report, assignment_id)
        if not (
            verified.get("delivery_persisted") is True
            and verified.get("lease_released") is True
            and verified.get("pr") == report["pr_url"] == task.pr_url
            and report["project_id"] == task.project_id
            and report["issue_ref"] == task.issue_ref
            and report["from_session_id"] == task.session_id == stopped_session
            and report["checkpoint_commit"] == checkpoint
            and (task.branch is None or task.branch == report["branch"])
        ):
            raise PolicyViolation("Unconfirmed delivery, stoppage or checkpoint")
        require_clean(report, {"acceptance_criteria": task.acceptance_criteria})
        self._release_lease_for_assignment(assignment_id, reason="pr_created", actor_id=actor_id)
        task.status = AssignmentStatus.IN_REVIEW
        task.updated_at = utc_now()

    def request_changes(self, assignment_id: str, *, actor_id: str, reason: str) -> None:
        assignment = self._get_assignment(assignment_id)
        if assignment.status is not AssignmentStatus.IN_REVIEW:
            raise InvalidTransition("Only an In Review assignment can receive review changes")
        assignment.status = AssignmentStatus.REWORK_QUEUED
        assignment.updated_at = utc_now()
        self._event(
            EventType.ASSIGNMENT_REWORK_QUEUED,
            project_id=assignment.project_id,
            aggregate_type="assignment",
            aggregate_id=assignment_id,
            actor_id=actor_id,
            payload={"reason": reason, "preferred_agent_id": assignment.agent_id},
        )

    def start_rework(
        self,
        assignment_id: str,
        *,
        session_id: str,
        actor_id: str,
        leader_reviewing_pr: bool = False,
    ) -> Assignment:
        previous = self._get_assignment(assignment_id)
        if previous.status is not AssignmentStatus.REWORK_QUEUED:
            raise InvalidTransition("Assignment is not in the Rework Queue")
        session = self._get_session(session_id)
        if session.project_id != previous.project_id:
            raise PolicyViolation("Rework must remain within the same project")
        member = self._get_member(session.project_id, session.agent_id)
        if member.account_id != session.account_id:
            raise PolicyViolation("Rework Session account does not match its project member")
        if leader_reviewing_pr:
            raise PolicyViolation("Leader is reviewing a PR and cannot issue new rework delegation")
        account = self._get_account(session.account_id)
        ensure_account_can_start(account)
        ensure_member_can_start(member)
        ensure_session_can_execute(session)
        ensure_single_active_per_worker(
            self.assignments.values(), project_id=session.project_id, agent_id=session.agent_id
        )
        ensure_single_active_per_account_in_project(
            self.assignments.values(), project_id=session.project_id, account_id=session.account_id
        )
        # Create a new execution attempt. Preserve the original review attempt for audit.
        new_assignment = self.create_assignment(
            project_id=previous.project_id,
            issue_ref=previous.issue_ref,
            agent_id=session.agent_id,
            session_id=session_id,
            points=previous.points,
            actor_id=actor_id,
            parent_assignment_id=previous.assignment_id,
            acceptance_criteria=list(previous.acceptance_criteria) or None,
        )
        self.start_assignment(new_assignment.assignment_id, actor_id=actor_id)
        previous.status = AssignmentStatus.SUPERSEDED
        previous.updated_at = utc_now()
        self._event(
            EventType.ASSIGNMENT_REWORK_STARTED,
            project_id=previous.project_id,
            aggregate_type="assignment",
            aggregate_id=new_assignment.assignment_id,
            actor_id=actor_id,
            payload={"session_id": session_id, "previous_assignment_id": previous.assignment_id},
        )
        return new_assignment

    def complete_after_merge(self, assignment_id: str, *, actor_id: str, merged: bool) -> None:
        assignment = self._get_assignment(assignment_id)
        if assignment.status is not AssignmentStatus.IN_REVIEW:
            raise InvalidTransition("Only an In Review assignment can be completed after merge")
        if not merged:
            raise PolicyViolation("Assignment cannot complete before its PR is merged")
        assignment.status = AssignmentStatus.COMPLETED
        assignment.updated_at = utc_now()
        self._event(
            EventType.ASSIGNMENT_COMPLETED,
            project_id=assignment.project_id,
            aggregate_type="assignment",
            aggregate_id=assignment_id,
            actor_id=actor_id,
            payload={"pr_url": assignment.pr_url},
        )

    def handoff(
        self,
        assignment_id: str,
        *,
        actor_id: str,
        checkpoint_commit: str,
        checkpoint_pushed: bool,
        completed: list[str],
        remaining: list[str],
        changed_files: list[str],
        tests_run: list[dict[str, Any]],
        blockers: list[str] | None = None,
        next_steps: list[str] | None = None,
        known_pitfalls: list[str] | None = None,
        passed_ids: tuple[str, ...] = (),
    ) -> HandoffReport:
        assignment = self._get_assignment(assignment_id)
        if assignment.status is not AssignmentStatus.ACTIVE or assignment.pr_url:
            raise InvalidTransition("Handoff requires active work without a pending PR")
        if not checkpoint_commit.strip() or not checkpoint_pushed:
            raise PolicyViolation("Handoff requires a pushed checkpoint Commit")
        if not completed and not remaining:
            raise PolicyViolation("Handoff report must describe completed or remaining work")
        report = HandoffReport(
            handoff_id=new_id("handoff"),
            assignment_id=assignment_id,
            project_id=assignment.project_id,
            issue_ref=assignment.issue_ref,
            from_session_id=assignment.session_id,
            checkpoint_commit=checkpoint_commit,
            checkpoint_pushed=checkpoint_pushed,
            completed=completed,
            remaining=remaining,
            changed_files=changed_files,
            tests_run=tests_run,
            blockers=blockers or [],
            next_steps=[] if next_steps is None else next_steps,
            known_pitfalls=[] if known_pitfalls is None else known_pitfalls,
            acceptance_checklist=acceptance_checklist(
                {"acceptance_criteria": assignment.acceptance_criteria}, passed_ids
            ),
        )
        require_clean(asdict(report), {"acceptance_criteria": assignment.acceptance_criteria}, transfer=True)
        self.handoffs[report.handoff_id] = deepcopy(report)
        assignment.status = AssignmentStatus.HANDED_OFF
        assignment.updated_at = utc_now()
        self._event(
            EventType.ASSIGNMENT_HANDED_OFF,
            project_id=assignment.project_id,
            aggregate_type="assignment",
            aggregate_id=assignment_id,
            actor_id=actor_id,
            payload={"handoff_id": report.handoff_id, "checkpoint_commit": checkpoint_commit},
        )
        return report

    def confirm_handoff(
        self, handoff_id: str, *, actor_id: str, stopped_session: str, checkpoint: str,
    ) -> None:
        """Leader confirms stoppage and the independently checked remote SHA."""
        report = self.handoffs[handoff_id]
        task = self._get_assignment(report.assignment_id)
        if actor_id != self.projects[task.project_id].leader_agent_id:
            raise PolicyViolation("Only the project Leader can confirm handoff")
        if (
            task.status is not AssignmentStatus.HANDED_OFF
            or self._get_session(task.session_id).status is SessionStatus.UNKNOWN
            or stopped_session != task.session_id or stopped_session != report.from_session_id
            or report.checkpoint_pushed is not True or not checkpoint
            or report.checkpoint_commit != checkpoint
            or report.project_id != task.project_id or report.issue_ref != task.issue_ref
        ):
            raise PolicyViolation("Confirm stopped Session and pushed handoff checkpoint")
        require_clean(asdict(report), {"acceptance_criteria": task.acceptance_criteria}, transfer=True)
        self._release_lease_for_assignment(task.assignment_id, reason="handoff", actor_id=actor_id)

    def reassign_after_handoff(
        self,
        assignment_id: str,
        *,
        new_agent_id: str,
        new_session_id: str,
        actor_id: str,
    ) -> Assignment:
        previous = self._get_assignment(assignment_id)
        if previous.status is not AssignmentStatus.HANDED_OFF:
            raise InvalidTransition("Only a handed-off assignment can be reassigned")
        if any(
            lease.assignment_id == assignment_id and lease.status is not LeaseStatus.RELEASED
            for lease in self.leases.values()
        ):
            raise PolicyViolation("Leader must confirm handoff before reassignment")
        session = self._get_session(new_session_id)
        if session.project_id != previous.project_id or session.agent_id != new_agent_id:
            raise PolicyViolation("New Session does not match the requested project Agent")
        return self.create_assignment(
            project_id=previous.project_id,
            issue_ref=previous.issue_ref,
            agent_id=new_agent_id,
            session_id=new_session_id,
            points=previous.points,
            actor_id=actor_id,
            parent_assignment_id=previous.assignment_id,
            acceptance_criteria=list(previous.acceptance_criteria),
        )

    def mark_session_unknown(self, session_id: str, *, actor_id: str) -> None:
        session = self._get_session(session_id)
        if session.status is SessionStatus.ENDED:
            raise InvalidTransition("An ended Session cannot become Unknown")
        session.status = SessionStatus.UNKNOWN
        session.last_reported_at = utc_now()
        self._event(
            EventType.SESSION_STATUS_CHANGED,
            project_id=session.project_id,
            aggregate_type="session",
            aggregate_id=session_id,
            actor_id=actor_id,
            payload={"status": SessionStatus.UNKNOWN.value, "lease_released": False},
        )
        # Intentionally do not release any lease: Unknown is not proof of termination.


    def disable_member(self, project_id: str, agent_id: str, *, actor_id: str) -> None:
        member = self._get_member(project_id, agent_id)
        if member.status is not MembershipStatus.ENABLED:
            raise InvalidTransition(f"Cannot disable membership in state {member.status}")
        member.status = MembershipStatus.DISABLED
        self._cancel_reserved_for_member(project_id, agent_id, actor_id=actor_id, reason="member_disabled")
        self._event(
            EventType.MEMBERSHIP_DISABLED,
            project_id=project_id,
            aggregate_type="project_agent",
            aggregate_id=agent_id,
            actor_id=actor_id,
        )

    def enable_member(self, project_id: str, agent_id: str, *, actor_id: str) -> None:
        member = self._get_member(project_id, agent_id)
        if member.status is not MembershipStatus.DISABLED:
            raise InvalidTransition(f"Cannot enable membership in state {member.status}")
        member.status = MembershipStatus.ENABLED
        self._event(
            EventType.MEMBERSHIP_ENABLED,
            project_id=project_id,
            aggregate_type="project_agent",
            aggregate_id=agent_id,
            actor_id=actor_id,
        )

    def _cancel_reserved_for_member(
        self, project_id: str, agent_id: str, *, actor_id: str, reason: str
    ) -> None:
        for assignment in self.assignments.values():
            if (
                assignment.project_id == project_id
                and assignment.agent_id == agent_id
                and assignment.status is AssignmentStatus.RESERVED
            ):
                assignment.status = AssignmentStatus.CANCELLED
                assignment.reserved_session_id = None
                assignment.updated_at = utc_now()
                self._event(
                    EventType.ASSIGNMENT_CANCELLED,
                    project_id=project_id,
                    aggregate_type="assignment",
                    aggregate_id=assignment.assignment_id,
                    actor_id=actor_id,
                    payload={"reason": reason, "issue_ref": assignment.issue_ref},
                )

    def request_member_retirement(self, project_id: str, agent_id: str, *, actor_id: str) -> None:
        member = self._get_member(project_id, agent_id)
        if member.status is MembershipStatus.REMOVED:
            raise InvalidTransition("Removed membership cannot enter retiring")
        member.status = MembershipStatus.RETIRING
        self._cancel_reserved_for_member(project_id, agent_id, actor_id=actor_id, reason="member_retiring")
        self._event(
            EventType.MEMBERSHIP_RETIRING,
            project_id=project_id,
            aggregate_type="project_agent",
            aggregate_id=agent_id,
            actor_id=actor_id,
        )

    def remove_member(self, project_id: str, agent_id: str, *, actor_id: str) -> None:
        member = self._get_member(project_id, agent_id)
        if member.status is not MembershipStatus.RETIRING:
            raise PolicyViolation("Membership must be retiring before final removal")
        held = [
            lease
            for lease in self.leases.values()
            if lease.project_id == project_id
            and lease.agent_id == agent_id
            and lease.status is not LeaseStatus.RELEASED
        ]
        if held:
            raise PolicyViolation("Cannot remove member while an execution lease is still held")
        member.status = MembershipStatus.REMOVED
        self._event(
            EventType.MEMBERSHIP_REMOVED,
            project_id=project_id,
            aggregate_type="project_agent",
            aggregate_id=agent_id,
            actor_id=actor_id,
        )

    def request_account_suspension(self, account_id: str, *, actor_id: str = _ADMIN_ACTOR) -> None:
        account = self._get_account(account_id)
        if account.status not in {AccountStatus.ACTIVE, AccountStatus.SUSPENDING}:
            raise InvalidTransition(f"Cannot suspend account in state {account.status}")
        account.status = AccountStatus.SUSPENDING
        for assignment in self.assignments.values():
            if assignment.account_id == account_id and assignment.status is AssignmentStatus.RESERVED:
                assignment.status = AssignmentStatus.CANCELLED
                assignment.reserved_session_id = None
                assignment.updated_at = utc_now()
                self._event(
                    EventType.ASSIGNMENT_CANCELLED,
                    project_id=assignment.project_id,
                    aggregate_type="assignment",
                    aggregate_id=assignment.assignment_id,
                    actor_id=actor_id,
                    payload={"reason": "account_suspending", "issue_ref": assignment.issue_ref},
                )
        self._event(
            EventType.ACCOUNT_SUSPENSION_REQUESTED,
            project_id="_global",
            aggregate_type="account",
            aggregate_id=account_id,
            actor_id=actor_id,
        )

    def finalize_account_suspension(self, account_id: str, *, actor_id: str = _ADMIN_ACTOR) -> None:
        account = self._get_account(account_id)
        if account.status is not AccountStatus.SUSPENDING:
            raise InvalidTransition("Account must be suspending before final suspension")
        held = [
            lease
            for lease in self.leases.values()
            if lease.account_id == account_id and lease.status is not LeaseStatus.RELEASED
        ]
        if held:
            raise PolicyViolation("Cannot finish suspension while any project still holds this account")
        account.status = AccountStatus.SUSPENDED
        self._event(
            EventType.ACCOUNT_SUSPENDED,
            project_id="_global",
            aggregate_type="account",
            aggregate_id=account_id,
            actor_id=actor_id,
        )

    def restore_account(self, account_id: str, *, actor_id: str = _ADMIN_ACTOR) -> None:
        account = self._get_account(account_id)
        if account.status is not AccountStatus.SUSPENDED:
            raise InvalidTransition("Only a fully suspended account can be restored")
        account.status = AccountStatus.ACTIVE
        self._event(
            EventType.ACCOUNT_RESTORED,
            project_id="_global",
            aggregate_type="account",
            aggregate_id=account_id,
            actor_id=actor_id,
        )

    def remove_account(self, account_id: str, *, actor_id: str = _ADMIN_ACTOR) -> None:
        account = self._get_account(account_id)
        if account.status is not AccountStatus.SUSPENDED:
            raise PolicyViolation("Account must be fully suspended before global removal")
        if any(
            lease.account_id == account_id and lease.status is not LeaseStatus.RELEASED
            for lease in self.leases.values()
        ):
            raise PolicyViolation("Cannot remove account while an execution lease is held")
        active_memberships = [
            member
            for member in self.memberships.values()
            if member.account_id == account_id and member.status is not MembershipStatus.REMOVED
        ]
        if active_memberships:
            raise PolicyViolation("Remove the account from every project before global removal")
        account.status = AccountStatus.REMOVED
        self._event(
            EventType.ACCOUNT_REMOVED,
            project_id="_global",
            aggregate_type="account",
            aggregate_id=account_id,
            actor_id=actor_id,
        )

    def _release_lease_for_assignment(self, assignment_id: str, *, reason: str, actor_id: str) -> None:
        matching = [
            lease
            for lease in self.leases.values()
            if lease.assignment_id == assignment_id and lease.status is not LeaseStatus.RELEASED
        ]
        for lease in matching:
            lease.status = LeaseStatus.RELEASED
            lease.released_at = utc_now()
            lease.release_reason = reason
            self._event(
                EventType.LEASE_RELEASED,
                project_id=lease.project_id,
                aggregate_type="execution_lease",
                aggregate_id=lease.lease_id,
                actor_id=actor_id,
                payload={"assignment_id": assignment_id, "reason": reason},
            )

    def get_assignment(self, assignment_id: str) -> Assignment:
        return self._get_assignment(assignment_id)

    def get_leases_for_account(self, account_id: str) -> list[ExecutionLease]:
        """Return detached snapshots of the account's complete lease history."""
        return [deepcopy(lease) for lease in self.leases.values() if lease.account_id == account_id]

    def get_active_leases_for_account(self, account_id: str) -> list[ExecutionLease]:
        """Return detached snapshots of concurrent leases across projects."""
        return [
            deepcopy(lease)
            for lease in self.leases.values()
            if lease.account_id == account_id
            and lease.status in {LeaseStatus.HELD, LeaseStatus.RELEASE_REQUESTED}
        ]

    def _get_project(self, project_id: str) -> ProjectRuntime:
        try:
            return self.projects[project_id]
        except KeyError as exc:
            raise NotFoundError(f"Project {project_id} does not exist") from exc

    def _get_account(self, account_id: str) -> Account:
        try:
            return self.accounts[account_id]
        except KeyError as exc:
            raise NotFoundError(f"Account {account_id} does not exist") from exc

    def _get_member(self, project_id: str, agent_id: str) -> ProjectAgent:
        try:
            return self.memberships[(project_id, agent_id)]
        except KeyError as exc:
            raise NotFoundError(f"Agent {agent_id} is not registered in project {project_id}") from exc

    def _get_session(self, session_id: str) -> Session:
        try:
            return self.sessions[session_id]
        except KeyError as exc:
            raise NotFoundError(f"Session {session_id} does not exist") from exc

    def _get_assignment(self, assignment_id: str) -> Assignment:
        try:
            return self.assignments[assignment_id]
        except KeyError as exc:
            raise NotFoundError(f"Assignment {assignment_id} does not exist") from exc
