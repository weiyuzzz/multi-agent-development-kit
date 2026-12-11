from __future__ import annotations

import hashlib
import json
import unittest
from copy import deepcopy
from urllib.parse import unquote

from madk_core.errors import ConflictError, NotFoundError, PolicyViolation
from madk_core.github_adapter import GitHubProjectAdapter
from madk_core.github_client import GitHubApiError, GitHubConflictError, GitHubFile


PROJECT_REPOSITORY = "acme/project-madk"
BUSINESS_REPOSITORY = "acme/business"
ISSUE_REF = "acme/business#12"
CHECKPOINT_SHA = "a" * 40
GITHUB_USER_ID = 108586793
LEADER_CREDENTIAL = "leader-secret-credential-with-at-least-32-chars"
WORKER_CREDENTIAL = "worker-secret-credential-with-at-least-32-chars"
WORKER_B_CREDENTIAL = "worker-b-secret-credential-with-at-least-32-chars"
INSTALLATION_CREDENTIAL = "installation-agent-secret-credential-at-least-32"


def _credential_digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def agent_registry() -> dict:
    return {
        "schema_version": "1.0",
        "agents": [
            {
                "agent_id": "leader-a",
                "account_id": "codex-leader-account",
                "github_user_id": GITHUB_USER_ID,
                "credential_sha256": _credential_digest(LEADER_CREDENTIAL),
                "status": "enabled",
            },
            {
                "agent_id": "worker-a",
                "account_id": "codex-worker-account",
                "github_user_id": GITHUB_USER_ID,
                "credential_sha256": _credential_digest(WORKER_CREDENTIAL),
                "status": "enabled",
            },
            {
                "agent_id": "worker-b",
                "account_id": "codex-worker-b-account",
                "github_user_id": GITHUB_USER_ID,
                "credential_sha256": _credential_digest(WORKER_B_CREDENTIAL),
                "status": "enabled",
            },
            {
                "agent_id": "worker-installation",
                "account_id": "codex-installation-account",
                "github_installation_id": 987654,
                "credential_sha256": _credential_digest(INSTALLATION_CREDENTIAL),
                "status": "enabled",
            },
        ],
    }


def project_config() -> dict:
    return {
        "schema_version": "1.0",
        "project_id": "project-a",
        "name": "Project A",
        "leader": {"agent_id": "leader-a", "mode": "manager_only"},
        "repositories": [
            {"full_name": BUSINESS_REPOSITORY, "role": "primary", "default_branch": "main"}
        ],
        "policies": {
            "max_active_per_worker": 1,
            "max_reserved_per_worker": 1,
            "account_usage_index": "global_registry",
            "max_active_per_account_per_project": 1,
            "cross_project_active_allowed": True,
            "leader_dispatch_mode": "serial_during_pr_review",
            "unknown_session_releases_lease": False,
        },
    }


def assignment_packet() -> dict:
    return {
        "schema_version": "1.0",
        "assignment_id": "asg_123456789abc",
        "project_id": "project-a",
        "issue_ref": ISSUE_REF,
        "assignment_type": "active",
        "goal": "Implement a small API endpoint",
        "scope": ["src/api.py", "tests/test_api.py"],
        "out_of_scope": ["UI redesign"],
        "acceptance_criteria": ["The endpoint returns a valid JSON response"],
        "dependencies": [],
        "points": 3,
        "branch": "feat/issue-12-api-endpoint",
        "tests": ["python -m pytest -q"],
        "delivery": ["Push a branch", "Open a PR"],
        "reserved_continuation_authorized": False,
        "preferred_worker_agent_id": "worker-a",
        "created_by_leader": "leader-a",
    }


def handoff_report() -> dict:
    return {
        "schema_version": "1.0",
        "handoff_id": "handoff_123456789abc",
        "assignment_id": "asg_123456789abc",
        "project_id": "project-a",
        "issue_ref": ISSUE_REF,
        "from_session_id": "session-worker-a",
        "branch": "feat/issue-12-api-endpoint",
        "checkpoint_commit": CHECKPOINT_SHA,
        "checkpoint_pushed": True,
        "completed": ["Created the API route"],
        "remaining": ["Add integration tests"],
        "changed_files": ["src/api.py"],
        "tests_run": [{"command": "python -m pytest -q", "result": "passed"}],
        "blockers": [],
        "quota_observation_id": None,
        "created_at": "2026-12-10T12:00:00Z",
    }


class FakeGitHubClient:
    def __init__(self) -> None:
        self.files: dict[tuple[str, str], GitHubFile] = {
            (PROJECT_REPOSITORY, ".madk/project.json"): GitHubFile(
                json.dumps(project_config()), "config-sha"
            ),
            (PROJECT_REPOSITORY, ".madk/agents.json"): GitHubFile(
                json.dumps(agent_registry()), "agents-sha"
            ),
        }
        self.authenticated_user = {"id": GITHUB_USER_ID, "login": "weiyuzzz"}
        self.authenticated_installation = {"id": 987654}
        self.user_api_error: Exception | None = None
        self.issue = {
            "id": 1200,
            "number": 12,
            "title": "Implement API endpoint",
            "state": "open",
        }
        self.comments: list[dict] = []
        self.next_comment_id = 1
        self.commit_sha = CHECKPOINT_SHA
        self.branch_name = assignment_packet()["branch"]
        self.branch_head_sha = CHECKPOINT_SHA
        self.branch_exists = True
        self.compare_status = "identical"
        self.compare_too_large = False
        self.branch_api_error: Exception | None = None
        self.compare_api_error: Exception | None = None
        self.fail_next_comment = False
        self.inject_event_conflict = False
        self.put_count = 0
        self.get_json_calls: list[tuple[str, dict | None]] = []
        self.compare_calls: list[str] = []

    def get_contents(self, repository: str, path: str, *, ref: str | None = None) -> GitHubFile:
        try:
            return self.files[(repository, path)]
        except KeyError as exc:
            raise NotFoundError(f"Missing file {repository}/{path}") from exc

    def put_contents(
        self,
        repository: str,
        path: str,
        content: str,
        *,
        message: str,
        sha: str | None = None,
        branch: str | None = None,
    ) -> dict:
        self.put_count += 1
        key = (repository, path)
        current = self.files.get(key)

        if path == ".madk/events/events.jsonl" and self.inject_event_conflict:
            self.inject_event_conflict = False
            external = {
                "schema_version": "1.0",
                "event_id": "evt_external",
                "event_type": "session.registered",
                "project_id": "project-a",
                "aggregate_type": "session",
                "aggregate_id": "session-external",
                "actor_id": "worker-external",
                "occurred_at": "2026-12-10T11:00:00Z",
                "recorded_at": "2026-12-10T11:00:00Z",
                "idempotency_key": "external-session-registration",
                "expected_revision": 0,
                "payload": {},
            }
            self.files[key] = GitHubFile(json.dumps(external) + "\n", "events-sha-external")
            raise GitHubConflictError(
                "simulated SHA conflict", status_code=409, path=path
            )

        if current is None and sha is not None:
            raise GitHubConflictError("file was deleted", status_code=409, path=path)
        if current is not None and sha != current.sha:
            raise GitHubConflictError("SHA does not match", status_code=409, path=path)

        new_sha = f"blob-{self.put_count}"
        self.files[key] = GitHubFile(content, new_sha)
        return {"content": {"sha": new_sha}, "commit": {"sha": f"commit-{self.put_count}"}}

    def get_json(self, path: str, *, params: dict | None = None):
        self.get_json_calls.append((path, params))
        if path == "/user":
            if self.user_api_error is not None:
                raise self.user_api_error
            return deepcopy(self.authenticated_user)
        if path == "/installation":
            return deepcopy(self.authenticated_installation)
        if path == f"/repos/{BUSINESS_REPOSITORY}/issues/12":
            return deepcopy(self.issue)
        if path == f"/repos/{BUSINESS_REPOSITORY}/issues/12/comments":
            page = int((params or {}).get("page", 1))
            start = (page - 1) * 100
            return deepcopy(self.comments[start : start + 100])
        if path.startswith(f"/repos/{BUSINESS_REPOSITORY}/commits/"):
            requested = path.rsplit("/", 1)[-1]
            if self.commit_sha and self.commit_sha.startswith(requested):
                return {"sha": self.commit_sha}
            raise NotFoundError(f"Commit {requested} not found")
        branch_prefix = f"/repos/{BUSINESS_REPOSITORY}/branches/"
        if path.startswith(branch_prefix):
            if self.branch_api_error is not None:
                raise self.branch_api_error
            requested_branch = unquote(path[len(branch_prefix):])
            if not self.branch_exists or requested_branch != self.branch_name:
                raise NotFoundError(f"Branch {requested_branch} not found")
            return {
                "name": self.branch_name,
                "commit": {"sha": self.branch_head_sha},
            }
        compare_prefix = f"/repos/{BUSINESS_REPOSITORY}/compare/"
        if path.startswith(compare_prefix):
            self.compare_calls.append(path)
            if self.compare_api_error is not None:
                raise self.compare_api_error
            return {
                "status": self.compare_status,
                "too_large": self.compare_too_large,
            }
        raise NotFoundError(f"Unexpected GET {path}")

    def post_json(self, path: str, payload: dict):
        if self.fail_next_comment:
            self.fail_next_comment = False
            raise GitHubApiError("simulated comment outage", status_code=503, path=path)
        if path != f"/repos/{BUSINESS_REPOSITORY}/issues/12/comments":
            raise NotFoundError(f"Unexpected POST {path}")
        comment = {"id": self.next_comment_id, "body": payload["body"]}
        self.next_comment_id += 1
        self.comments.append(comment)
        return comment


class GitHubProjectAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = FakeGitHubClient()
        self.adapter = GitHubProjectAdapter(
            self.client,
            PROJECT_REPOSITORY,
            config_path=".madk/project.json",
            agents_path=".madk/agents.json",
        )

    def register_worker_session(
        self,
        session_id: str = "session-worker-a",
        *,
        credential: str = WORKER_CREDENTIAL,
        actor_id: str = "worker-a",
    ) -> dict:
        return self.adapter.register_session(
            session_id,
            actor_credential=credential,
            actor_id=actor_id,
        )

    def publish_assignment(self, packet: dict | None = None) -> dict:
        return self.adapter.publish_assignment(
            packet or assignment_packet(),
            actor_credential=LEADER_CREDENTIAL,
            actor_id="leader-a",
        )

    def publish_handoff(self, report: dict | None = None) -> dict:
        self.register_worker_session()
        return self.adapter.publish_handoff(
            report or handoff_report(),
            actor_credential=WORKER_CREDENTIAL,
            actor_id="worker-a",
        )

    def test_loads_and_validates_project_config(self) -> None:
        config = self.adapter.load_project_config()
        self.assertEqual(config["project_id"], "project-a")

    def test_rejects_issue_outside_project_repository_allowlist(self) -> None:
        with self.assertRaises(PolicyViolation):
            self.adapter.get_issue("acme/unrelated#99")
        self.assertEqual(self.client.get_json_calls, [])

    def test_rejects_pull_request_disguised_as_issue(self) -> None:
        self.client.issue["pull_request"] = {"url": "https://api.github.com/pulls/12"}
        with self.assertRaises(PolicyViolation):
            self.adapter.get_issue(ISSUE_REF)

    def test_rejects_closed_issue_for_new_assignment(self) -> None:
        self.client.issue["state"] = "closed"
        with self.assertRaises(PolicyViolation):
            self.publish_assignment(assignment_packet())
        self.assertEqual(self.adapter.read_events(), [])

    def test_assignment_packet_is_persisted_and_published(self) -> None:
        packet = assignment_packet()
        result = self.publish_assignment(packet)

        self.assertTrue(result["comment_created"])
        self.assertEqual(result["event_revision"], 1)
        self.assertEqual(result["assignment_path"], ".madk/assignments/asg_123456789abc.json")
        self.assertEqual(len(self.adapter.read_events()), 1)
        self.assertEqual(self.adapter.read_events()[0]["event_type"], "assignment.created")
        stored = self.client.get_contents(
            PROJECT_REPOSITORY, result["assignment_path"]
        )
        self.assertEqual(json.loads(stored.content), packet)
        self.assertEqual(len(self.client.comments), 1)
        self.assertEqual(
            self.adapter.get_assignment_packet(ISSUE_REF, packet["assignment_id"]),
            packet,
        )

    def test_repeated_assignment_publish_is_idempotent(self) -> None:
        packet = assignment_packet()
        first = self.publish_assignment(packet)
        second = self.publish_assignment(packet)

        self.assertTrue(first["comment_created"])
        self.assertFalse(second["comment_created"])
        self.assertEqual(first["comment_id"], second["comment_id"])
        self.assertEqual(len(self.adapter.read_events()), 1)
        self.assertEqual(len(self.client.comments), 1)

    def test_changed_payload_cannot_reuse_an_immutable_assignment_id(self) -> None:
        packet = assignment_packet()
        self.publish_assignment(packet)
        changed = assignment_packet()
        changed["goal"] = "A different goal"
        with self.assertRaises(ConflictError):
            self.publish_assignment(changed)
        self.assertEqual(len(self.adapter.read_events()), 1)
        self.assertEqual(len(self.client.comments), 1)

    def test_event_append_retries_sha_conflict_without_losing_remote_event(self) -> None:
        self.client.inject_event_conflict = True
        result = self.publish_assignment(assignment_packet())

        events = self.adapter.read_events()
        self.assertEqual(result["event_revision"], 2)
        self.assertEqual(len(events), 2)
        self.assertEqual(events[0]["event_id"], "evt_external")
        self.assertEqual(events[1]["event_type"], "assignment.created")
        self.assertEqual(events[1]["expected_revision"], 1)

    def test_partial_publish_can_be_retried_after_comment_outage(self) -> None:
        self.client.fail_next_comment = True
        with self.assertRaises(GitHubApiError):
            self.publish_assignment(assignment_packet())

        self.assertEqual(len(self.adapter.read_events()), 1)
        self.assertIn(
            (PROJECT_REPOSITORY, ".madk/assignments/asg_123456789abc.json"),
            self.client.files,
        )

        result = self.publish_assignment(assignment_packet())
        self.assertTrue(result["comment_created"])
        self.assertEqual(len(self.adapter.read_events()), 1)
        self.assertEqual(len(self.client.comments), 1)

    def test_handoff_requires_a_pushed_checkpoint_flag(self) -> None:
        report = handoff_report()
        report["checkpoint_pushed"] = False
        with self.assertRaises(PolicyViolation):
            self.adapter.publish_handoff(
                report, actor_credential=WORKER_CREDENTIAL, actor_id="worker-a"
            )
        self.assertEqual(self.adapter.read_events(), [])

    def test_handoff_requires_commit_to_exist_in_business_repository(self) -> None:
        self.publish_assignment(assignment_packet())
        self.client.commit_sha = "b" * 40
        with self.assertRaises(NotFoundError):
            self.publish_handoff(handoff_report())
        self.assertEqual(
            [event["event_type"] for event in self.adapter.read_events()],
            ["assignment.created", "session.registered"],
        )

    def test_handoff_report_is_persisted_and_published(self) -> None:
        self.publish_assignment(assignment_packet())
        report = handoff_report()
        result = self.publish_handoff(report)

        self.assertTrue(result["checkpoint_verified"])
        self.assertTrue(result["checkpoint_branch_verified"])
        self.assertEqual(result["branch_head_commit"], CHECKPOINT_SHA)
        self.assertEqual(result["branch_compare_status"], "identical")
        self.assertEqual(
            self.client.compare_calls,
            [
                f"/repos/{BUSINESS_REPOSITORY}/compare/"
                f"{CHECKPOINT_SHA}...{CHECKPOINT_SHA}"
            ],
        )
        self.assertTrue(result["comment_created"])
        self.assertEqual(result["event_revision"], 3)
        self.assertEqual(self.adapter.get_handoff_report(report["handoff_id"]), report)
        self.assertEqual(
            [event["event_type"] for event in self.adapter.read_events()],
            ["assignment.created", "session.registered", "assignment.handed_off"],
        )
        self.assertEqual(len(self.client.comments), 2)

    def test_handoff_accepts_checkpoint_behind_assigned_branch_head(self) -> None:
        self.publish_assignment(assignment_packet())
        self.client.branch_head_sha = "b" * 40
        self.client.compare_status = "behind"

        result = self.publish_handoff(handoff_report())

        self.assertTrue(result["checkpoint_branch_verified"])
        self.assertEqual(result["branch_compare_status"], "behind")
        self.assertEqual(
            self.client.compare_calls[-1],
            f"/repos/{BUSINESS_REPOSITORY}/compare/"
            f"{'b' * 40}...{CHECKPOINT_SHA}",
        )
        self.assertEqual(
            [event["event_type"] for event in self.adapter.read_events()],
            ["assignment.created", "session.registered", "assignment.handed_off"],
        )

    def test_handoff_rejects_checkpoint_ahead_of_assigned_branch(self) -> None:
        self.publish_assignment(assignment_packet())
        self.client.branch_head_sha = "b" * 40
        self.client.compare_status = "ahead"

        with self.assertRaisesRegex(PolicyViolation, "compare status: ahead"):
            self.publish_handoff(handoff_report())

        self.assertEqual(
            [event["event_type"] for event in self.adapter.read_events()],
            ["assignment.created", "session.registered"],
        )

    def test_handoff_rejects_diverged_checkpoint(self) -> None:
        self.publish_assignment(assignment_packet())
        self.client.branch_head_sha = "b" * 40
        self.client.compare_status = "diverged"

        with self.assertRaisesRegex(PolicyViolation, "compare status: diverged"):
            self.publish_handoff(handoff_report())

        self.assertEqual(
            [event["event_type"] for event in self.adapter.read_events()],
            ["assignment.created", "session.registered"],
        )

    def test_handoff_rejects_missing_assigned_branch(self) -> None:
        self.publish_assignment(assignment_packet())
        self.client.branch_exists = False

        with self.assertRaisesRegex(PolicyViolation, "Assigned branch .* was not found"):
            self.publish_handoff(handoff_report())

        self.assertEqual(self.client.compare_calls, [])
        self.assertEqual(
            [event["event_type"] for event in self.adapter.read_events()],
            ["assignment.created", "session.registered"],
        )

    def test_handoff_surfaces_branch_api_errors(self) -> None:
        self.publish_assignment(assignment_packet())
        self.client.branch_api_error = GitHubApiError(
            "simulated branch API outage", status_code=503, path="/branches"
        )

        with self.assertRaises(GitHubApiError):
            self.publish_handoff(handoff_report())

        self.assertEqual(self.adapter.read_events()[0]["event_type"], "assignment.created")

    def test_handoff_surfaces_compare_api_errors(self) -> None:
        self.publish_assignment(assignment_packet())
        self.client.compare_api_error = GitHubApiError(
            "simulated compare API outage", status_code=503, path="/compare"
        )

        with self.assertRaises(GitHubApiError):
            self.publish_handoff(handoff_report())

        self.assertEqual(
            [event["event_type"] for event in self.adapter.read_events()],
            ["assignment.created", "session.registered"],
        )

    def test_handoff_rejects_oversized_compare_response(self) -> None:
        self.publish_assignment(assignment_packet())
        self.client.compare_too_large = True

        with self.assertRaisesRegex(PolicyViolation, "too large to verify safely"):
            self.publish_handoff(handoff_report())

        self.assertEqual(
            [event["event_type"] for event in self.adapter.read_events()],
            ["assignment.created", "session.registered"],
        )

    def test_repeated_handoff_publish_is_idempotent(self) -> None:
        self.publish_assignment(assignment_packet())
        report = handoff_report()
        first = self.publish_handoff(report)
        second = self.publish_handoff(report)

        self.assertTrue(first["comment_created"])
        self.assertFalse(second["comment_created"])
        self.assertEqual(len(self.adapter.read_events()), 3)
        self.assertEqual(len(self.client.comments), 2)

    def test_invalid_assignment_points_are_rejected_before_writes(self) -> None:
        packet = assignment_packet()
        packet["points"] = 4
        with self.assertRaises(PolicyViolation):
            self.publish_assignment(packet)
        self.assertEqual(self.adapter.read_events(), [])
        self.assertEqual(self.client.comments, [])

    def test_invalid_handoff_timestamp_is_rejected_before_writes(self) -> None:
        report = handoff_report()
        report["created_at"] = "not-a-date"
        with self.assertRaises(PolicyViolation):
            self.adapter.publish_handoff(
                report, actor_credential=WORKER_CREDENTIAL, actor_id="worker-a"
            )
        self.assertEqual(self.adapter.read_events(), [])

    def test_handoff_requires_a_matching_stored_assignment(self) -> None:
        report = handoff_report()
        with self.assertRaises(PolicyViolation):
            self.adapter.publish_handoff(
                report, actor_credential=WORKER_CREDENTIAL, actor_id="worker-a"
            )
        self.assertEqual(self.adapter.read_events(), [])

    def test_handoff_rejects_a_branch_different_from_the_assignment(self) -> None:
        self.publish_assignment(assignment_packet())
        report = handoff_report()
        report["branch"] = "feature/unrelated"
        with self.assertRaises(PolicyViolation):
            self.publish_handoff(report)
        self.assertEqual(
            [event["event_type"] for event in self.adapter.read_events()],
            ["assignment.created", "session.registered"],
        )

    def test_authenticated_github_user_and_per_agent_secret_resolve_distinct_agents(self) -> None:
        actor, _ = self.adapter._authenticate_actor(WORKER_B_CREDENTIAL, "worker-b")
        self.assertEqual(actor["agent_id"], "worker-b")
        self.assertEqual(actor["authenticated_github_user_id"], GITHUB_USER_ID)

    def test_github_app_installation_token_resolves_agent_identity(self) -> None:
        self.client.user_api_error = GitHubApiError(
            "installation token cannot read /user", status_code=403, path="/user"
        )
        actor, _ = self.adapter._authenticate_actor(
            INSTALLATION_CREDENTIAL, "worker-installation"
        )
        self.assertEqual(actor["agent_id"], "worker-installation")
        self.assertEqual(actor["authenticated_identity_type"], "installation")
        self.assertEqual(actor["authenticated_identity_id"], 987654)

    def test_github_app_installation_session_registration_persists_installation_identity(self) -> None:
        self.client.user_api_error = GitHubApiError(
            "installation token cannot read /user", status_code=403, path="/user"
        )
        result = self.adapter.register_session(
            "session-app-worker",
            actor_credential=INSTALLATION_CREDENTIAL,
            actor_id="worker-installation",
        )
        self.assertEqual(result["agent_id"], "worker-installation")
        session = json.loads(
            self.client.get_contents(
                PROJECT_REPOSITORY, ".madk/sessions/session-app-worker.json"
            ).content
        )
        self.assertEqual(session["github_identity_type"], "installation")
        self.assertEqual(session["github_identity_id"], 987654)

    def test_assignment_rejects_worker_attempting_leader_action(self) -> None:
        with self.assertRaisesRegex(PolicyViolation, "Only the configured Active Leader"):
            self.adapter.publish_assignment(
                assignment_packet(), actor_credential=WORKER_CREDENTIAL
            )
        self.assertEqual(self.adapter.read_events(), [])
        self.assertEqual(self.client.comments, [])

    def test_assignment_rejects_unknown_agent_credential(self) -> None:
        with self.assertRaisesRegex(PolicyViolation, "not authenticated as an Agent"):
            self.adapter.publish_assignment(
                assignment_packet(),
                actor_credential="unknown-agent-credential-with-at-least-32-chars",
            )
        self.assertEqual(self.adapter.read_events(), [])

    def test_assignment_rejects_github_user_id_mismatch(self) -> None:
        self.client.authenticated_user = {"id": GITHUB_USER_ID + 1, "login": "someone-else"}
        with self.assertRaisesRegex(PolicyViolation, "does not match the authenticated GitHub identity"):
            self.adapter.publish_assignment(
                assignment_packet(), actor_credential=LEADER_CREDENTIAL
            )
        self.assertEqual(self.adapter.read_events(), [])

    def test_assignment_rejects_actor_id_assertion_mismatch(self) -> None:
        with self.assertRaisesRegex(PolicyViolation, "does not match the authenticated Agent"):
            self.adapter.publish_assignment(
                assignment_packet(),
                actor_credential=LEADER_CREDENTIAL,
                actor_id="worker-a",
            )
        self.assertEqual(self.adapter.read_events(), [])

    def test_assignment_rejects_disabled_leader(self) -> None:
        registry_file = self.client.files[(PROJECT_REPOSITORY, ".madk/agents.json")]
        registry = json.loads(registry_file.content)
        registry["agents"][0]["status"] = "disabled"
        self.client.files[(PROJECT_REPOSITORY, ".madk/agents.json")] = GitHubFile(
            json.dumps(registry), "agents-disabled"
        )
        with self.assertRaisesRegex(PolicyViolation, "Agent is disabled"):
            self.publish_assignment()
        self.assertEqual(self.adapter.read_events(), [])

    def test_assignment_rejects_disabled_or_unknown_worker(self) -> None:
        registry_file = self.client.files[(PROJECT_REPOSITORY, ".madk/agents.json")]
        registry = json.loads(registry_file.content)
        registry["agents"][1]["status"] = "disabled"
        self.client.files[(PROJECT_REPOSITORY, ".madk/agents.json")] = GitHubFile(
            json.dumps(registry), "agents-worker-disabled"
        )
        with self.assertRaisesRegex(PolicyViolation, "worker-a is disabled"):
            self.publish_assignment()
        self.assertEqual(self.adapter.read_events(), [])

        packet = assignment_packet()
        packet["preferred_worker_agent_id"] = "worker-not-in-project"
        self.client.files[(PROJECT_REPOSITORY, ".madk/agents.json")] = GitHubFile(
            json.dumps(agent_registry()), "agents-reset"
        )
        with self.assertRaisesRegex(PolicyViolation, "not registered in this project"):
            self.publish_assignment(packet)
        self.assertEqual(self.adapter.read_events(), [])

    def test_assignment_requires_worker_and_creator_bindings(self) -> None:
        packet = assignment_packet()
        packet["preferred_worker_agent_id"] = None
        with self.assertRaisesRegex(PolicyViolation, "preferred_worker_agent_id"):
            self.publish_assignment(packet)

        packet = assignment_packet()
        packet["created_by_leader"] = "worker-a"
        with self.assertRaisesRegex(PolicyViolation, "created_by_leader"):
            self.publish_assignment(packet)
        self.assertEqual(self.adapter.read_events(), [])

    def test_assignment_rejects_leader_as_worker_without_user_authorization(self) -> None:
        packet = assignment_packet()
        packet["preferred_worker_agent_id"] = "leader-a"
        with self.assertRaisesRegex(PolicyViolation, "Leader-as-Worker mode is authorized"):
            self.publish_assignment(packet)
        self.assertEqual(self.adapter.read_events(), [])

    def test_handoff_requires_a_registered_session(self) -> None:
        self.publish_assignment()
        with self.assertRaisesRegex(PolicyViolation, "is not registered in this project"):
            self.adapter.publish_handoff(
                handoff_report(), actor_credential=WORKER_CREDENTIAL
            )
        self.assertEqual(
            [event["event_type"] for event in self.adapter.read_events()],
            ["assignment.created"],
        )

    def test_handoff_rejects_another_registered_worker(self) -> None:
        self.publish_assignment()
        self.register_worker_session(
            "session-worker-b",
            credential=WORKER_B_CREDENTIAL,
            actor_id="worker-b",
        )
        report = handoff_report()
        report["from_session_id"] = "session-worker-b"
        with self.assertRaisesRegex(PolicyViolation, "not the Worker assigned"):
            self.adapter.publish_handoff(
                report,
                actor_credential=WORKER_B_CREDENTIAL,
                actor_id="worker-b",
            )
        self.assertEqual(
            [event["event_type"] for event in self.adapter.read_events()],
            ["assignment.created", "session.registered"],
        )

    def test_handoff_rejects_session_registered_to_a_different_agent(self) -> None:
        self.publish_assignment()
        self.register_worker_session(
            "session-worker-b",
            credential=WORKER_B_CREDENTIAL,
            actor_id="worker-b",
        )
        report = handoff_report()
        report["from_session_id"] = "session-worker-b"
        with self.assertRaisesRegex(PolicyViolation, "not owned by the authenticated Agent"):
            self.adapter.publish_handoff(
                report,
                actor_credential=WORKER_CREDENTIAL,
                actor_id="worker-a",
            )

    def test_handoff_rejects_disabled_worker_after_session_registration(self) -> None:
        self.publish_assignment()
        self.register_worker_session()
        registry = json.loads(
            self.client.files[(PROJECT_REPOSITORY, ".madk/agents.json")].content
        )
        registry["agents"][1]["status"] = "disabled"
        self.client.files[(PROJECT_REPOSITORY, ".madk/agents.json")] = GitHubFile(
            json.dumps(registry), "agents-disabled-after-session"
        )
        with self.assertRaisesRegex(PolicyViolation, "Agent is disabled"):
            self.adapter.publish_handoff(
                handoff_report(), actor_credential=WORKER_CREDENTIAL
            )

    def test_register_session_is_idempotent_and_bound_to_agent(self) -> None:
        first = self.register_worker_session()
        second = self.register_worker_session()
        self.assertTrue(first["created"])
        self.assertFalse(second["created"])
        self.assertEqual(first["session_path"], ".madk/sessions/session-worker-a.json")
        events = self.adapter.read_events()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["event_type"], "session.registered")

    def test_session_id_cannot_be_reused_by_another_agent(self) -> None:
        self.register_worker_session()
        with self.assertRaises(ConflictError):
            self.register_worker_session(
                "session-worker-a",
                credential=WORKER_B_CREDENTIAL,
                actor_id="worker-b",
            )

    def test_existing_assignment_comment_marker_with_different_content_is_rejected(self) -> None:
        packet = assignment_packet()
        self.publish_assignment(packet)
        changed = dict(packet)
        changed["goal"] = "Tampered comment payload"
        payload = json.dumps(changed, ensure_ascii=False, indent=2, sort_keys=True)
        self.client.comments[0]["body"] = (
            f"<!-- madk:assignment:{packet['assignment_id']} -->\\n"
            "## MADK Assignment Packet\\n\\n"
            f"~~~json\\n{payload}\\n~~~\\n"
        )
        with self.assertRaises(ConflictError):
            self.publish_assignment(packet)


if __name__ == "__main__":
    unittest.main()
