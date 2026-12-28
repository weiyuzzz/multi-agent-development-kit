from __future__ import annotations

import unittest

from madk_core.engine import ProtocolEngine
from madk_core.enums import (
    AccountStatus,
    AssignmentStatus,
    LeaderWorkerMode,
    MembershipStatus,
    SessionStatus,
)
from madk_core.errors import InvalidTransition, PolicyViolation
from madk_core.models import Account, ProjectAgent, ProjectRuntime, Session


class ProtocolEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = ProtocolEngine()
        self.engine.register_project(ProjectRuntime(project_id="project-a", leader_agent_id="leader-agent"))
        self.engine.add_account(
            Account(
                account_id="acct-codex-a",
                platform="codex",
                username="codex-a",
                platform_account_id="platform-100",
            )
        )
        self.engine.add_member(
            ProjectAgent(
                project_id="project-a",
                agent_id="agent-a",
                account_id="acct-codex-a",
                display_name="Codex A",
            )
        )
        self.engine.register_session(
            Session(
                session_id="session-a1",
                project_id="project-a",
                agent_id="agent-a",
                account_id="acct-codex-a",
                status=SessionStatus.ACTIVE,
            ),
            actor_id="worker-a",
        )

    def assignment(self, issue: str = "owner/backend#101", *, session: str = "session-a1", agent: str = "agent-a", project: str = "project-a", points: int = 3):
        return self.engine.create_assignment(
            project_id=project,
            issue_ref=issue,
            agent_id=agent,
            session_id=session,
            points=points,
            acceptance_criteria=["review"],
            actor_id=self.engine.projects[project].leader_agent_id,
        )

    def test_leader_cannot_take_worker_task_without_user_authorization(self) -> None:
        self.engine.add_member(
            ProjectAgent(
                project_id="project-a",
                agent_id="leader-agent",
                account_id="acct-codex-a",
                display_name="Project Leader",
            )
        )
        self.engine.register_session(
            Session(
                session_id="leader-session",
                project_id="project-a",
                agent_id="leader-agent",
                account_id="acct-codex-a",
                status=SessionStatus.ACTIVE,
            ),
            actor_id="leader-agent",
        )
        with self.assertRaises(PolicyViolation):
            self.engine.create_assignment(
                project_id="project-a",
                issue_ref="owner/backend#501",
                agent_id="leader-agent",
                session_id="leader-session",
                points=2,
                actor_id="leader-agent",
            )
        self.engine.authorize_leader_as_worker(
            "project-a", mode=LeaderWorkerMode.MANAGER_AND_WORKER_PAUSED_MANAGEMENT, authorized_by="user"
        )
        assignment = self.engine.create_assignment(
            project_id="project-a",
            issue_ref="owner/backend#501",
            agent_id="leader-agent",
            session_id="leader-session",
            points=2,
            actor_id="leader-agent",
        )
        self.assertEqual(assignment.agent_id, "leader-agent")

    def test_same_account_cannot_run_two_active_assignments_in_one_project(self) -> None:
        self.engine.add_member(
            ProjectAgent(
                project_id="project-a",
                agent_id="agent-a-alias",
                account_id="acct-codex-a",
                display_name="Second session identity",
            )
        )
        self.engine.register_session(
            Session(
                session_id="session-a2",
                project_id="project-a",
                agent_id="agent-a-alias",
                account_id="acct-codex-a",
                status=SessionStatus.ACTIVE,
            ),
            actor_id="worker-a2",
        )
        first = self.assignment("owner/backend#101")
        second = self.assignment("owner/backend#102", session="session-a2", agent="agent-a-alias")
        self.engine.start_assignment(first.assignment_id, actor_id="leader-agent")
        with self.assertRaises(PolicyViolation):
            self.engine.start_assignment(second.assignment_id, actor_id="leader-agent")

    def test_issue_reference_must_be_repository_qualified(self) -> None:
        with self.assertRaises(PolicyViolation):
            self.assignment("#101")

    def test_fibonacci_points_are_enforced(self) -> None:
        with self.assertRaises(PolicyViolation):
            self.assignment(points=4)

    def confirm(self, task, **overrides):
        report = {
            "schema_version": "1.0",
            "assignment_id": task.assignment_id,
            "project_id": task.project_id,
            "issue_ref": task.issue_ref,
            "from_session_id": task.session_id,
            "branch": "topic",
            "base": "main",
            "checkpoint_commit": "a" * 40,
            "pr_url": task.pr_url,
            "changed_files": ["file"],
            "remaining": [], "blockers": [],
            "acceptance_checklist": [{"id": "ac-1", "description": "review", "passes": True}],
            "completed": ["done"],
            "tests_run": [{"command": "pytest", "result": "passed"}],
        }
        args = {
            "actor_id": "leader-agent",
            "stopped_session": task.session_id,
            "checkpoint": "a" * 40,
            "verified": {
                "report": report,
                "pr": task.pr_url,
                "delivery_persisted": True,
                "lease_released": True,
            },
        }
        self.engine.confirm_delivery(task.assignment_id, **(args | overrides))

    def test_pr_requires_verified_delivery_and_leader_stop(self) -> None:
        assignment = self.assignment()
        self.engine.start_assignment(assignment.assignment_id, actor_id="leader-agent")
        self.engine.create_pr(
            assignment.assignment_id,
            pr_url="https://github.com/owner/backend/pull/10",
            actor_id="agent-a",
        )
        for bad in ({"actor_id": "agent-a"}, {"stopped_session": "other"},
                    {"checkpoint": "b"*40}, {"verified": {}}):
            with self.assertRaises(PolicyViolation):
                self.confirm(assignment, **bad)
        self.assertEqual(self.engine.get_leases_for_account("acct-codex-a")[0].status.value, "held")
        self.confirm(assignment)
        self.assertEqual(self.engine.get_assignment(assignment.assignment_id).status, AssignmentStatus.IN_REVIEW)
        leases = self.engine.get_leases_for_account("acct-codex-a")
        self.assertEqual(len(leases), 1)
        self.assertEqual(leases[0].status.value, "released")

    def test_unknown_session_does_not_release_lease(self) -> None:
        assignment = self.assignment()
        self.engine.start_assignment(assignment.assignment_id, actor_id="leader-agent")
        self.engine.mark_session_unknown("session-a1", actor_id="system")
        self.assertEqual(self.engine.get_assignment(assignment.assignment_id).status, AssignmentStatus.ACTIVE)
        leases = self.engine.get_leases_for_account("acct-codex-a")
        self.assertEqual(leases[0].status.value, "held")

    def test_reserved_can_continue_during_leader_pr_review(self) -> None:
        active = self.assignment("owner/backend#101")
        reserved = self.assignment("owner/backend#102")
        self.engine.reserve_assignment(reserved.assignment_id, actor_id="leader-agent")
        self.engine.start_assignment(active.assignment_id, actor_id="leader-agent")
        self.engine.create_pr(active.assignment_id, pr_url="https://github.com/o/r/pull/1", actor_id="agent-a")
        with self.assertRaises(PolicyViolation):
            self.engine.start_assignment(reserved.assignment_id, actor_id="agent-a")
        self.confirm(active)
        self.engine.start_assignment(reserved.assignment_id, actor_id="agent-a", leader_reviewing_pr=True)
        self.assertEqual(self.engine.get_assignment(reserved.assignment_id).status, AssignmentStatus.ACTIVE)

    def test_new_delegation_is_blocked_while_leader_reviews_pr(self) -> None:
        assignment = self.assignment()
        with self.assertRaises(PolicyViolation):
            self.engine.reserve_assignment(assignment.assignment_id, actor_id="leader-agent", leader_reviewing_pr=True)
        with self.assertRaises(PolicyViolation):
            self.engine.start_assignment(assignment.assignment_id, actor_id="leader-agent", leader_reviewing_pr=True)

    def test_same_account_can_run_active_work_in_different_projects(self) -> None:
        self.engine.register_project(ProjectRuntime(project_id="project-b", leader_agent_id="leader-b"))
        self.engine.add_member(
            ProjectAgent(
                project_id="project-b",
                agent_id="agent-b",
                account_id="acct-codex-a",
                display_name="Codex A in Project B",
            )
        )
        self.engine.register_session(
            Session(
                session_id="session-b1",
                project_id="project-b",
                agent_id="agent-b",
                account_id="acct-codex-a",
                status=SessionStatus.ACTIVE,
            ),
            actor_id="worker-b",
        )
        a = self.assignment("owner/backend#101")
        b = self.assignment("owner/mobile#201", session="session-b1", agent="agent-b", project="project-b")
        self.engine.start_assignment(a.assignment_id, actor_id="leader-agent")
        self.engine.start_assignment(b.assignment_id, actor_id="leader-b")
        active_leases = self.engine.get_active_leases_for_account("acct-codex-a")
        self.assertEqual(len(active_leases), 2)
        self.assertEqual({lease.project_id for lease in active_leases}, {"project-a", "project-b"})

    def test_assignment_criteria_and_handoff_snapshot(self):
        criteria = ["Check CLI", "Verify output"]
        task = self.engine.create_assignment(
            project_id="project-a", issue_ref="owner/backend#101", agent_id="agent-a",
            session_id="session-a1", points=3, actor_id="leader-agent", acceptance_criteria=criteria,
        )
        criteria.clear()
        self.assertEqual([row["passes"] for row in task.acceptance_checklist], [False, False])
        self.engine.start_assignment(task.assignment_id, actor_id="leader-agent")
        evidence = {
            "actor_id": "worker-a",
            "checkpoint_commit": "abc1234567890",
            "checkpoint_pushed": True,
            "completed": ["CLI"],
            "remaining": ["Output"],
            "changed_files": ["cli.py"],
            "tests_run": [{"command": "test", "result": "passed"}],
        }
        with self.assertRaises(PolicyViolation):
            self.engine.handoff(task.assignment_id, passed_ids=("ac-3",), **evidence)
        self.assertEqual(task.status, AssignmentStatus.ACTIVE)
        report = self.engine.handoff(task.assignment_id, passed_ids=("ac-1",), **evidence)
        self.assertEqual([r["passes"] for r in report.acceptance_checklist], [True, False])

    def test_handoff_requires_pushed_checkpoint_and_report(self) -> None:
        assignment = self.assignment()
        self.engine.start_assignment(assignment.assignment_id, actor_id="leader-agent")
        with self.assertRaises(PolicyViolation):
            self.engine.handoff(
                assignment.assignment_id,
                actor_id="worker-a",
                checkpoint_commit="abc123456",
                checkpoint_pushed=False,
                completed=["schema"],
                remaining=["API"],
                changed_files=["src/schema.py"],
                tests_run=[{"command": "test", "result": "passed"}],
            )
        report = self.engine.handoff(
            assignment.assignment_id,
            actor_id="worker-a",
            checkpoint_commit="abc1234567890",
            checkpoint_pushed=True,
            completed=["schema"],
            remaining=["API"],
            changed_files=["src/schema.py"],
            tests_run=[{"command": "pytest", "result": "passed"}],
            next_steps=["Run integration tests"],
            known_pitfalls=["Use a separate checkout"],
        )
        self.assertEqual(report.next_steps, ["Run integration tests"])
        self.assertEqual(report.known_pitfalls, ["Use a separate checkout"])
        self.assertTrue(report.checkpoint_pushed)
        self.assertEqual(self.engine.get_leases_for_account("acct-codex-a")[0].status.value, "held")
        for actor, sha in [("worker-a", report.checkpoint_commit), ("leader-agent", "wrong")]:
            with self.assertRaises(PolicyViolation):
                self.engine.confirm_handoff(
                    report.handoff_id, actor_id=actor, stopped_session="session-a1", checkpoint=sha,
                )
        self.engine.confirm_handoff(
            report.handoff_id, actor_id="leader-agent", stopped_session="session-a1",
            checkpoint=report.checkpoint_commit,
        )
        self.assertEqual(self.engine.get_assignment(assignment.assignment_id).status, AssignmentStatus.HANDED_OFF)
        self.assertEqual(self.engine.get_leases_for_account("acct-codex-a")[0].status.value, "released")

    def test_retiring_member_cannot_start_and_cannot_be_removed_while_lease_held(self) -> None:
        assignment = self.assignment()
        self.engine.start_assignment(assignment.assignment_id, actor_id="leader-agent")
        self.engine.request_member_retirement("project-a", "agent-a", actor_id="web-admin")
        self.assertEqual(self.engine.memberships[("project-a", "agent-a")].status, MembershipStatus.RETIRING)
        with self.assertRaises(PolicyViolation):
            self.engine.remove_member("project-a", "agent-a", actor_id="web-admin")
        report = self.engine.handoff(
            assignment.assignment_id,
            actor_id="worker-a",
            checkpoint_commit="abc1234567890",
            checkpoint_pushed=True,
            completed=["partial implementation"],
            remaining=["finish API"],
            changed_files=["api.py"],
            tests_run=[{"command": "test", "result": "passed"}],
        )
        self.engine.confirm_handoff(
            report.handoff_id, actor_id="leader-agent", stopped_session=report.from_session_id,
            checkpoint=report.checkpoint_commit,
        )
        self.engine.remove_member("project-a", "agent-a", actor_id="web-admin")
        self.assertEqual(self.engine.memberships[("project-a", "agent-a")].status, MembershipStatus.REMOVED)

    def test_account_suspension_waits_for_all_project_leases(self) -> None:
        self.engine.register_project(ProjectRuntime(project_id="project-b", leader_agent_id="leader-b"))
        self.engine.add_member(
            ProjectAgent(
                project_id="project-b",
                agent_id="agent-b",
                account_id="acct-codex-a",
                display_name="Codex A in Project B",
            )
        )
        self.engine.register_session(
            Session(
                session_id="session-b1",
                project_id="project-b",
                agent_id="agent-b",
                account_id="acct-codex-a",
                status=SessionStatus.ACTIVE,
            ),
            actor_id="worker-b",
        )
        assignment_a = self.assignment("owner/backend#101")
        assignment_b = self.assignment("owner/mobile#201", session="session-b1", agent="agent-b", project="project-b")
        self.engine.start_assignment(assignment_a.assignment_id, actor_id="leader-agent")
        self.engine.start_assignment(assignment_b.assignment_id, actor_id="leader-b")
        self.engine.request_account_suspension("acct-codex-a")
        self.assertEqual(self.engine.accounts["acct-codex-a"].status, AccountStatus.SUSPENDING)
        with self.assertRaises(PolicyViolation):
            self.engine.finalize_account_suspension("acct-codex-a")
        report = self.engine.handoff(
            assignment_a.assignment_id,
            actor_id="worker-a",
            checkpoint_commit="abc1234567890",
            checkpoint_pushed=True,
            completed=["partial A"],
            remaining=["remaining A"],
            changed_files=["a.py"],
            tests_run=[{"command": "test", "result": "passed"}],
        )
        self.engine.confirm_handoff(
            report.handoff_id, actor_id="leader-agent", stopped_session=report.from_session_id,
            checkpoint=report.checkpoint_commit,
        )
        with self.assertRaises(PolicyViolation):
            self.engine.finalize_account_suspension("acct-codex-a")
        report = self.engine.handoff(
            assignment_b.assignment_id,
            actor_id="worker-b",
            checkpoint_commit="def1234567890",
            checkpoint_pushed=True,
            completed=["partial B"],
            remaining=["remaining B"],
            changed_files=["b.py"],
            tests_run=[{"command": "test", "result": "passed"}],
        )
        self.engine.confirm_handoff(
            report.handoff_id, actor_id="leader-b", stopped_session=report.from_session_id,
            checkpoint=report.checkpoint_commit,
        )
        self.engine.finalize_account_suspension("acct-codex-a")
        self.assertEqual(self.engine.accounts["acct-codex-a"].status, AccountStatus.SUSPENDED)

    def test_rework_does_not_preempt_original_workers_active_task(self) -> None:
        original = self.assignment()
        self.engine.start_assignment(original.assignment_id, actor_id="leader-agent")
        self.engine.create_pr(original.assignment_id, pr_url="https://github.com/o/r/pull/10", actor_id="agent-a")
        self.confirm(original)
        self.engine.request_changes(original.assignment_id, actor_id="leader-agent", reason="Add missing validation")

        other = self.assignment("owner/backend#102")
        self.engine.start_assignment(other.assignment_id, actor_id="leader-agent")
        assignment_count_before = len(self.engine.assignments)
        with self.assertRaises(PolicyViolation):
            self.engine.start_rework(original.assignment_id, session_id="session-a1", actor_id="leader-agent")
        self.assertEqual(self.engine.get_assignment(original.assignment_id).status, AssignmentStatus.REWORK_QUEUED)
        self.assertEqual(len(self.engine.assignments), assignment_count_before)

    def test_assignment_cannot_complete_before_pr_merge(self) -> None:
        assignment = self.assignment()
        self.engine.start_assignment(assignment.assignment_id, actor_id="leader-agent")
        self.engine.create_pr(assignment.assignment_id, pr_url="https://github.com/o/r/pull/11", actor_id="agent-a")
        self.confirm(assignment)
        with self.assertRaises(PolicyViolation):
            self.engine.complete_after_merge(assignment.assignment_id, actor_id="leader-agent", merged=False)
        self.engine.complete_after_merge(assignment.assignment_id, actor_id="leader-agent", merged=True)
        self.assertEqual(self.engine.get_assignment(assignment.assignment_id).status, AssignmentStatus.COMPLETED)

    def test_ended_session_cannot_be_reactivated(self) -> None:
        self.engine.set_session_status("session-a1", SessionStatus.ENDED, actor_id="worker-a")
        with self.assertRaises(InvalidTransition):
            self.engine.set_session_status("session-a1", SessionStatus.ACTIVE, actor_id="worker-a")

    def test_disabling_member_revokes_reserved_authorization(self) -> None:
        reserved = self.assignment("owner/backend#108")
        self.engine.reserve_assignment(reserved.assignment_id, actor_id="leader-agent")
        self.engine.disable_member("project-a", "agent-a", actor_id="leader-agent")
        self.assertEqual(self.engine.memberships[("project-a", "agent-a")].status, MembershipStatus.DISABLED)
        self.assertEqual(self.engine.get_assignment(reserved.assignment_id).status, AssignmentStatus.CANCELLED)

    def test_retirement_revokes_reserved_authorization(self) -> None:
        reserved = self.assignment("owner/backend#109")
        self.engine.reserve_assignment(reserved.assignment_id, actor_id="leader-agent")
        self.engine.request_member_retirement("project-a", "agent-a", actor_id="web-admin")
        self.assertEqual(self.engine.get_assignment(reserved.assignment_id).status, AssignmentStatus.CANCELLED)

    def test_account_suspension_revokes_reserved_authorization(self) -> None:
        reserved = self.assignment("owner/backend#110")
        self.engine.reserve_assignment(reserved.assignment_id, actor_id="leader-agent")
        self.engine.request_account_suspension("acct-codex-a")
        self.assertEqual(self.engine.get_assignment(reserved.assignment_id).status, AssignmentStatus.CANCELLED)

    def test_new_project_membership_rejects_suspended_account(self) -> None:
        self.engine.request_account_suspension("acct-codex-a")
        self.engine.finalize_account_suspension("acct-codex-a")
        self.engine.register_project(ProjectRuntime(project_id="project-c", leader_agent_id="leader-c"))
        with self.assertRaises(PolicyViolation):
            self.engine.add_member(
                ProjectAgent(
                    project_id="project-c",
                    agent_id="agent-c",
                    account_id="acct-codex-a",
                    display_name="Suspended Codex",
                )
            )

    def test_leader_change_revokes_previous_leader_worker_authorization(self) -> None:
        self.engine.authorize_leader_as_worker(
            "project-a", mode=LeaderWorkerMode.MANAGER_AND_WORKER_LIMITED, authorized_by="user"
        )
        self.engine.change_leader(
            "project-a", new_leader_agent_id="new-leader", actor_id="web-admin"
        )
        project = self.engine.projects["project-a"]
        self.assertEqual(project.leader_agent_id, "new-leader")
        self.assertEqual(project.leader_worker_mode, LeaderWorkerMode.MANAGER_ONLY)
        self.assertIsNone(project.worker_authorized_by)

    def test_account_can_be_restored_after_suspension(self) -> None:
        self.engine.request_account_suspension("acct-codex-a")
        self.engine.finalize_account_suspension("acct-codex-a")
        self.engine.restore_account("acct-codex-a")
        self.assertEqual(self.engine.accounts["acct-codex-a"].status, AccountStatus.ACTIVE)

    def test_account_removal_requires_all_project_memberships_removed(self) -> None:
        self.engine.request_account_suspension("acct-codex-a")
        self.engine.finalize_account_suspension("acct-codex-a")
        with self.assertRaises(PolicyViolation):
            self.engine.remove_account("acct-codex-a")
        self.engine.request_member_retirement("project-a", "agent-a", actor_id="web-admin")
        self.engine.remove_member("project-a", "agent-a", actor_id="web-admin")
        self.engine.remove_account("acct-codex-a")
        self.assertEqual(self.engine.accounts["acct-codex-a"].status, AccountStatus.REMOVED)


if __name__ == "__main__":
    unittest.main()
