from __future__ import annotations

import hashlib
import json
import unittest
from copy import deepcopy
from unittest.mock import patch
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
    packet = assignment_packet()
    outcome = {k: packet[k] for k in ("goal", "scope", "acceptance_criteria")}
    outcome.update(
        state="ready", budget=13, spent=0, stalled=0, forecast_rises=0, simulation_rounds=0,
        split={"reason": "handoff", "impact": "supervised transfer in integration test"},
    )
    return {
        "schema_version": "1.0",
        "project_id": "project-a",
        "name": "Project A",
        "leader": {"agent_id": "leader-a", "mode": "manager_only"},
        "repositories": [
            {
                "full_name": BUSINESS_REPOSITORY,
                "role": "primary",
                "default_branch": "main",
                "smoke_command": ["python", "-B", "-c", "pass"],
            }
        ],
        "policies": {
            "dispatch": {"version": "1.0", "paused": False, "outcomes": {ISSUE_REF: outcome}},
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


def ownership_event(
    event_id: str,
    idempotency_key: str,
    *,
    payload_text: str = "",
) -> dict:
    return {
        "schema_version": "1.0",
        "event_id": event_id,
        "event_type": "session.registered",
        "project_id": "project-a",
        "aggregate_type": "session",
        "aggregate_id": event_id,
        "actor_id": "worker-a",
        "occurred_at": "2026-12-10T11:00:00Z",
        "recorded_at": "2026-12-10T11:00:00Z",
        "idempotency_key": idempotency_key,
        "expected_revision": None,
        "payload": {"description": payload_text},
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
        self.user_api_error: Exception | None = None
        self.issue = {
            "id": 1200,
            "number": 12,
            "title": "Implement API endpoint",
            "state": "open",
        }
        self.parent_issue: dict | None = None
        self.parent_lookup_error: Exception | None = None
        self.sub_issues: list[dict] = []
        self.comments: list[dict] = []
        self.next_comment_id = 1
        self.code_repository = BUSINESS_REPOSITORY
        self.commit_sha = CHECKPOINT_SHA
        self.branch_name = assignment_packet()["branch"]
        self.branch_head_sha = CHECKPOINT_SHA
        self.branch_exists = True
        self.compare_status = "identical"
        self.compare_too_large = False
        self.branch_api_error: Exception | None = None
        self.compare_api_error: Exception | None = None
        self.fail_next_comment = False
        self.inject_comment_race = False
        self.racing_comment_body: str | None = None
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

        if (
            path.startswith(".madk/events/partitions/")
            and current is not None
            and self.inject_event_conflict
        ):
            self.inject_event_conflict = False
            partition = json.loads(current.content)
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
                "expected_revision": partition["first_revision"] + len(partition["events"]) - 1,
                "payload": {},
            }
            partition["events"].append(external)
            content = json.dumps(partition, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
            self.files[key] = GitHubFile(content, "events-sha-external")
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
        if path == f"/repos/{PROJECT_REPOSITORY}":
            return {"full_name": PROJECT_REPOSITORY, "private": True, "visibility": "private"}
        if path == "/user":
            if self.user_api_error is not None:
                raise self.user_api_error
            return deepcopy(self.authenticated_user)
        if path == f"/repos/{BUSINESS_REPOSITORY}/issues/12":
            return deepcopy(self.issue)
        if path == f"/repos/{BUSINESS_REPOSITORY}/issues/12/parent":
            if self.parent_lookup_error is not None:
                raise self.parent_lookup_error
            if self.parent_issue is None:
                raise NotFoundError("No visible parent Issue")
            return deepcopy(self.parent_issue)
        if path == f"/repos/{BUSINESS_REPOSITORY}/issues/12/sub_issues":
            return deepcopy(self.sub_issues)
        if path == f"/repos/{BUSINESS_REPOSITORY}/issues/12/comments":
            page = int((params or {}).get("page", 1))
            start = (page - 1) * 100
            return deepcopy(self.comments[start : start + 100])
        if path.startswith(f"/repos/{BUSINESS_REPOSITORY}/commits/") and self.code_repository != BUSINESS_REPOSITORY:
            raise GitHubApiError("No commit found for SHA", status_code=422, path=path)
        if path.startswith(f"/repos/{self.code_repository}/commits/"):
            requested = path.rsplit("/", 1)[-1]
            if self.commit_sha and self.commit_sha.startswith(requested):
                return {"sha": self.commit_sha}
            raise NotFoundError(f"Commit {requested} not found")
        branch_prefix = f"/repos/{self.code_repository}/branches/"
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
        compare_prefix = f"/repos/{self.code_repository}/compare/"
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
        if self.inject_comment_race:
            self.inject_comment_race = False
            racing_body = self.racing_comment_body or payload["body"]
            self.comments.append({"id": self.next_comment_id, "body": racing_body})
            self.next_comment_id += 1
            self.racing_comment_body = None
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

    def make_installation_adapter(self, installation_id: int = 987654) -> GitHubProjectAdapter:
        self.enterContext(
            patch("madk_core.github_adapter.installation_for", return_value=installation_id)
        )
        return self.adapter

    def allow_business_repositories(self, *repositories: str) -> None:
        config_file = self.client.files[(PROJECT_REPOSITORY, ".madk/project.json")]
        config = json.loads(config_file.content)
        for repository in repositories:
            config["repositories"].append(
                {
                    "full_name": repository,
                    "role": "other",
                    "default_branch": "main",
                }
            )
        self.client.files[(PROJECT_REPOSITORY, ".madk/project.json")] = GitHubFile(
            json.dumps(config), "updated-config-sha"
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

    def test_context_fields_and_target_files(self):
        from pathlib import Path

        import jsonschema

        from madk_core.context import worker_task
        from madk_core.github_adapter import _validate_assignment_packet

        schema = json.loads((Path(__file__).parents[1] / "schemas/assignment-packet.schema.json").read_text())
        packet = assignment_packet()
        jsonschema.validate(packet, schema)
        self.assertNotIn("read_first", worker_task(packet))
        for key, value in (
            ("context_budget", False), ("context_budget", 0), ("context_budget", 1.5),
            ("read_first", "README"), ("read_first", ["../a"]), ("read_first", ["/a"]),
            ("read_first", ["a/./b"]), ("read_first", ["a\\b"]), ("read_first", ["a", "a"]),
        ):
            invalid = dict(packet, **{key: value})
            with self.assertRaises(PolicyViolation):
                _validate_assignment_packet(invalid)
            with self.assertRaises(jsonschema.ValidationError):
                jsonschema.validate(invalid, schema)

        path = "docs/a #1.md"
        packet.update(context_budget=8000, read_first=[path], delivery_repository=PROJECT_REPOSITORY)
        jsonschema.validate(packet, schema)
        self.assertEqual(worker_task(packet)["context_budget"], 8000)
        self.assertEqual(worker_task(packet)["read_first"], [path])
        original = self.client.get_json
        entry = {"type": "dir", "path": path}

        def read(url, *, params=None):
            if url == f"/repos/{PROJECT_REPOSITORY}/commits/HEAD":
                return {"sha": "a" * 40}
            if url == f"/repos/{PROJECT_REPOSITORY}/contents/docs/a%20%231.md":
                self.assertEqual(params, {"ref": "a" * 40})
                if not entry:
                    raise NotFoundError("missing")
                return entry
            return original(url, params=params)

        with patch.object(self.client, "get_json", read):
            for _ in range(2):
                with self.assertRaisesRegex(PolicyViolation, "read_first.*correct the path"):
                    self.publish_assignment(packet)
                entry.clear()
            self.assertEqual(self.adapter.read_events(), [])
            entry.update(type="file", path=path)
            self.publish_assignment(packet)
            entry.clear()
            self.assertFalse(self.publish_assignment(packet)["comment_created"])
            artifact = f".madk/assignments/{packet['assignment_id']}.json"
            del self.client.files[(PROJECT_REPOSITORY, artifact)]
            with self.assertRaisesRegex(PolicyViolation, "read_first"):
                self.publish_assignment(packet)
            self.assertNotIn((PROJECT_REPOSITORY, artifact), self.client.files)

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

    def test_existing_comment_with_equivalent_json_formatting_is_idempotent(self) -> None:
        packet = assignment_packet()
        first = self.publish_assignment(packet)
        payload = json.dumps(packet, ensure_ascii=False, indent=4)
        self.client.comments[0]["body"] = (
            f"<!-- madk:assignment:{packet['assignment_id']} -->\n"
            "## Alternate heading\n\n"
            f"~~~json\n{payload}\n~~~\n"
        )

        second = self.publish_assignment(packet)

        self.assertFalse(second["comment_created"])
        self.assertEqual(second["comment_status"], "existing")
        self.assertEqual(first["comment_id"], second["comment_id"])
        self.assertEqual(len(self.client.comments), 1)

    def test_assignment_comment_race_is_detected_after_post(self) -> None:
        self.client.inject_comment_race = True

        result = self.publish_assignment(assignment_packet())

        self.assertEqual(result["comment_status"], "duplicate")
        self.assertEqual(result["comment_id"], 1)
        self.assertEqual(result["comment_duplicate_ids"], [2])
        self.assertEqual(len(self.client.comments), 2)
        self.assertEqual(len(self.adapter.read_events()), 1)
        self.assertEqual(
            json.loads(self.client.get_contents(
                PROJECT_REPOSITORY, ".madk/assignments/asg_123456789abc.json"
            ).content),
            assignment_packet(),
        )

    def test_conflicting_comment_race_never_returns_successful_publish(self) -> None:
        packet = assignment_packet()
        conflicting = dict(packet)
        conflicting["goal"] = "Conflicting payload from concurrent publisher"
        payload = json.dumps(conflicting, ensure_ascii=False, indent=2, sort_keys=True)
        self.client.inject_comment_race = True
        self.client.racing_comment_body = (
            f"<!-- madk:assignment:{packet['assignment_id']} -->\n"
            "## MADK Assignment Packet\n\n"
            f"~~~json\n{payload}\n~~~\n"
        )

        with self.assertRaisesRegex(ConflictError, "Conflicting MADK marker payloads"):
            self.publish_assignment(packet)

        self.assertEqual(len(self.adapter.read_events()), 1)
        self.assertEqual(len(self.client.comments), 2)
        with self.assertRaises(ConflictError):
            self.publish_assignment(packet)

    def test_read_rejects_duplicate_marker_comments_and_uses_artifact_as_authority(self) -> None:
        self.client.inject_comment_race = True
        self.publish_assignment(assignment_packet())

        with self.assertRaisesRegex(ConflictError, "Duplicate equivalent MADK marker comments"):
            self.adapter.get_assignment_packet(ISSUE_REF, "asg_123456789abc")

    def test_reconciliation_reports_equivalent_duplicates_without_mutating_comments(self) -> None:
        self.client.comments.append({"id": 99, "body": "Human-authored note; do not alter"})
        self.client.inject_comment_race = True
        self.publish_assignment(assignment_packet())
        before = deepcopy(self.client.comments)

        report = self.adapter.reconcile_issue_comments(ISSUE_REF)

        self.assertEqual(report["status"], "duplicates")
        self.assertTrue(report["read_only"])
        self.assertEqual(report["mutations_performed"], 0)
        self.assertEqual(report["counts"]["duplicate"], 1)
        marker = report["markers"][0]
        self.assertEqual(marker["canonical_comment_id"], 1)
        self.assertEqual(marker["duplicate_comment_ids"], [2])
        self.assertEqual(self.client.comments, before)

    def test_reconciliation_reports_conflicting_payloads_and_preserves_all_comments(self) -> None:
        packet = assignment_packet()
        self.publish_assignment(packet)
        changed = dict(packet)
        changed["goal"] = "Manually edited conflicting comment"
        payload = json.dumps(changed, ensure_ascii=False, indent=2, sort_keys=True)
        self.client.comments[0]["body"] = (
            f"<!-- madk:assignment:{packet['assignment_id']} -->\n"
            "## MADK Assignment Packet\n\n"
            f"~~~json\n{payload}\n~~~\n"
        )
        before = deepcopy(self.client.comments)

        report = self.adapter.reconcile_issue_comments(ISSUE_REF)

        self.assertEqual(report["status"], "conflicts")
        self.assertEqual(report["markers"][0]["conflicting_comment_ids"], [1])
        self.assertEqual(self.client.comments, before)
        with self.assertRaises(ConflictError):
            self.adapter.get_assignment_packet(ISSUE_REF, packet["assignment_id"])

    def test_reconciliation_reports_missing_comment_after_partial_publication(self) -> None:
        self.client.fail_next_comment = True
        with self.assertRaises(GitHubApiError):
            self.publish_assignment(assignment_packet())

        report = self.adapter.reconcile_issue_comments(ISSUE_REF)

        self.assertEqual(report["status"], "incomplete")
        self.assertEqual(report["counts"]["missing_comment"], 1)
        self.assertEqual(report["markers"][0]["artifact_status"], "present")
        self.assertEqual(report["markers"][0]["event_status"], "present")
        self.assertEqual(report["markers"][0]["comment_ids"], [])

    def test_handoff_comment_race_is_detected_and_read_reports_duplicate(self) -> None:
        self.publish_assignment(assignment_packet())
        self.client.inject_comment_race = True

        result = self.publish_handoff(handoff_report())

        self.assertEqual(result["comment_status"], "duplicate")
        self.assertEqual(result["comment_duplicate_ids"], [3])
        with self.assertRaisesRegex(ConflictError, "Duplicate equivalent MADK marker comments"):
            self.adapter.get_handoff_report("handoff_123456789abc")
        reconciliation = self.adapter.reconcile_issue_comments(ISSUE_REF)
        self.assertEqual(reconciliation["status"], "duplicates")
        self.assertEqual(reconciliation["counts"]["duplicate"], 1)
        self.assertEqual(reconciliation["markers"][1]["kind"], "handoff")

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

    def test_legacy_jsonl_is_read_before_migration_and_migrated_without_changes(self) -> None:
        legacy_events = [
            ownership_event("evt_legacy_1", "legacy-key-1"),
            ownership_event("evt_legacy_2", "legacy-key-2"),
        ]
        legacy_content = "".join(
            json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n"
            for event in legacy_events
        )
        self.client.files[(PROJECT_REPOSITORY, ".madk/events/events.jsonl")] = GitHubFile(
            legacy_content, "legacy-events-sha"
        )

        self.assertEqual(self.adapter.read_events(), legacy_events)
        result = self.adapter.migrate_event_log()

        self.assertTrue(result["migrated"])
        self.assertEqual(result["event_count"], 2)
        self.assertEqual(self.adapter.read_events(), legacy_events)
        self.assertEqual(
            self.client.get_contents(PROJECT_REPOSITORY, ".madk/events/events.jsonl").sha,
            "legacy-events-sha",
        )
        manifest = json.loads(
            self.client.get_contents(PROJECT_REPOSITORY, ".madk/events/manifest.json").content
        )
        self.assertEqual(manifest["schema_version"], "2.0")
        self.assertEqual(manifest["legacy_source_sha"], "legacy-events-sha")

        appended = ownership_event("evt_after_migration", "after-migration")
        self.assertEqual(self.adapter._append_event(appended), 3)
        events = self.adapter.read_events()
        self.assertEqual([event["event_id"] for event in events], [
            "evt_legacy_1", "evt_legacy_2", "evt_after_migration"
        ])
        self.assertEqual(events[-1]["expected_revision"], 2)

    def test_legacy_migration_splits_history_at_partition_size_boundary(self) -> None:
        events = [
            ownership_event(f"evt_legacy_{index}", f"legacy-key-{index}", payload_text="x" * 450)
            for index in range(5)
        ]
        legacy_content = "".join(
            json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n"
            for event in events
        )
        self.client.files[(PROJECT_REPOSITORY, ".madk/events/events.jsonl")] = GitHubFile(
            legacy_content, "large-legacy-sha"
        )
        adapter = GitHubProjectAdapter(
            self.client,
            PROJECT_REPOSITORY,
            config_path=".madk/project.json",
            agents_path=".madk/agents.json",
            event_partition_size_bytes=1400,
        )

        result = adapter.migrate_event_log()
        manifest = json.loads(
            self.client.get_contents(PROJECT_REPOSITORY, ".madk/events/manifest.json").content
        )
        partition_contents = [
            self.client.get_contents(
                PROJECT_REPOSITORY, f".madk/events/partitions/{partition_id}.json"
            ).content
            for partition_id in manifest["partitions"]
        ]

        self.assertTrue(result["migrated"])
        self.assertGreater(len(manifest["partitions"]), 1)
        self.assertTrue(all(len(content.encode("utf-8")) <= 1400 for content in partition_contents))
        self.assertEqual(adapter.read_events(), events)
        self.assertEqual(
            [json.loads(content)["state"] for content in partition_contents[:-1]],
            ["sealed"] * (len(partition_contents) - 1),
        )
        self.assertEqual(json.loads(partition_contents[-1])["state"], "open")

    def test_migration_is_idempotent_and_keeps_legacy_file_as_backup(self) -> None:
        event = ownership_event("evt_legacy_once", "legacy-once")
        legacy_content = json.dumps(event) + "\n"
        self.client.files[(PROJECT_REPOSITORY, ".madk/events/events.jsonl")] = GitHubFile(
            legacy_content, "legacy-once-sha"
        )

        first = self.adapter.migrate_event_log()
        second = self.adapter.migrate_event_log()

        self.assertTrue(first["migrated"])
        self.assertFalse(second["migrated"])
        self.assertEqual(first["partition_count"], second["partition_count"])
        self.assertEqual(self.adapter.read_events(), [event])
        self.assertEqual(
            self.client.get_contents(PROJECT_REPOSITORY, ".madk/events/events.jsonl").content,
            legacy_content,
        )

    def test_legacy_log_change_after_migration_fails_closed(self) -> None:
        event = ownership_event("evt_legacy_original", "legacy-original")
        legacy_content = json.dumps(event) + "\n"
        self.client.files[(PROJECT_REPOSITORY, ".madk/events/events.jsonl")] = GitHubFile(
            legacy_content, "legacy-original-sha"
        )
        self.adapter.migrate_event_log()
        changed_content = legacy_content + json.dumps(
            ownership_event("evt_old_writer", "old-writer")
        ) + "\n"
        self.client.files[(PROJECT_REPOSITORY, ".madk/events/events.jsonl")] = GitHubFile(
            changed_content, "legacy-changed-sha"
        )

        with self.assertRaisesRegex(ConflictError, "Stop old adapters"):
            self.adapter._append_event(ownership_event("evt_new", "new-key"))

    def test_partition_rollover_preserves_order_and_global_revision(self) -> None:
        adapter = GitHubProjectAdapter(
            self.client,
            PROJECT_REPOSITORY,
            config_path=".madk/project.json",
            agents_path=".madk/agents.json",
            event_partition_size_bytes=1400,
        )
        events = [
            ownership_event(f"evt_partition_{index}", f"partition-key-{index}", payload_text="p" * 450)
            for index in range(4)
        ]

        revisions = [adapter._append_event(event) for event in events]
        manifest = json.loads(
            self.client.get_contents(PROJECT_REPOSITORY, ".madk/events/manifest.json").content
        )
        stored = adapter.read_events()

        self.assertEqual(revisions, [1, 2, 3, 4])
        self.assertGreater(len(manifest["partitions"]), 1)
        self.assertEqual([event["event_id"] for event in stored], [
            event["event_id"] for event in events
        ])
        self.assertEqual([event["expected_revision"] for event in stored], [0, 1, 2, 3])

    def test_conflict_during_partition_seal_retries_without_losing_external_event(self) -> None:
        adapter = GitHubProjectAdapter(
            self.client,
            PROJECT_REPOSITORY,
            config_path=".madk/project.json",
            agents_path=".madk/agents.json",
            event_partition_size_bytes=1800,
        )
        first = ownership_event("evt_before_seal_race", "before-seal-race", payload_text="a" * 600)
        second = ownership_event("evt_after_seal_race", "after-seal-race", payload_text="b" * 600)
        adapter._append_event(first)
        self.client.inject_event_conflict = True

        revision = adapter._append_event(second)
        events = adapter.read_events()
        manifest = json.loads(
            self.client.get_contents(PROJECT_REPOSITORY, ".madk/events/manifest.json").content
        )

        self.assertEqual(revision, 3)
        self.assertEqual(
            [event["event_id"] for event in events],
            ["evt_before_seal_race", "evt_external", "evt_after_seal_race"],
        )
        self.assertEqual([event["expected_revision"] for event in events], [0, 1, 2])
        self.assertGreater(len(manifest["partitions"]), 1)

    def test_repeated_event_is_idempotent_even_after_its_partition_is_sealed(self) -> None:
        adapter = GitHubProjectAdapter(
            self.client,
            PROJECT_REPOSITORY,
            config_path=".madk/project.json",
            agents_path=".madk/agents.json",
            event_partition_size_bytes=1400,
        )
        first = ownership_event("evt_idempotent_first", "same-idempotency-key", payload_text="a" * 450)
        second = ownership_event("evt_idempotent_second", "second-idempotency-key", payload_text="b" * 450)
        adapter._append_event(first)
        adapter._append_event(second)

        self.assertEqual(adapter._append_event(first), 2)
        self.assertEqual([event["event_id"] for event in adapter.read_events()], [
            "evt_idempotent_first", "evt_idempotent_second"
        ])

    def test_sealed_partition_rejects_a_stale_writer_sha(self) -> None:
        adapter = GitHubProjectAdapter(
            self.client,
            PROJECT_REPOSITORY,
            config_path=".madk/project.json",
            agents_path=".madk/agents.json",
            event_partition_size_bytes=1400,
        )
        first = ownership_event("evt_seal_first", "seal-first", payload_text="a" * 450)
        second = ownership_event("evt_seal_second", "seal-second", payload_text="b" * 450)
        adapter._append_event(first)
        manifest = json.loads(
            self.client.get_contents(PROJECT_REPOSITORY, ".madk/events/manifest.json").content
        )
        old_partition_id = manifest["active_partition_id"]
        old_path = f".madk/events/partitions/{old_partition_id}.json"
        stale_file = self.client.get_contents(PROJECT_REPOSITORY, old_path)

        adapter._append_event(second)
        sealed_file = self.client.get_contents(PROJECT_REPOSITORY, old_path)
        self.assertNotEqual(stale_file.sha, sealed_file.sha)
        self.assertEqual(json.loads(sealed_file.content)["state"], "sealed")
        with self.assertRaises(GitHubConflictError):
            self.client.put_contents(
                PROJECT_REPOSITORY,
                old_path,
                stale_file.content + "\n",
                message="stale writer",
                sha=stale_file.sha,
            )

    def test_event_snapshot_is_immutable_and_does_not_compact_authoritative_history(self) -> None:
        self.adapter._append_event(ownership_event("evt_snapshot", "snapshot-event"))
        original_events = self.adapter.read_events()

        first = self.adapter.write_event_snapshot({"assignment_count": 1, "active": []})
        second = self.adapter.write_event_snapshot({"assignment_count": 1, "active": []})
        snapshot_file = self.client.get_contents(PROJECT_REPOSITORY, first["snapshot_path"])
        snapshot = json.loads(snapshot_file.content)

        self.assertEqual(first, second)
        self.assertEqual(snapshot["through_revision"], 1)
        self.assertEqual(snapshot["last_event_id"], "evt_snapshot")
        self.assertEqual(snapshot["state"], {"assignment_count": 1, "active": []})
        self.assertEqual(self.adapter.read_events(), original_events)
        manifest = json.loads(
            self.client.get_contents(PROJECT_REPOSITORY, ".madk/events/manifest.json").content
        )
        self.assertIn(
            (PROJECT_REPOSITORY, f".madk/events/partitions/{manifest['partitions'][0]}.json"),
            self.client.files,
        )

    def test_event_snapshot_changes_id_when_projection_changes_at_same_revision(self) -> None:
        first = self.adapter.write_event_snapshot({"state": "one"})
        second = self.adapter.write_event_snapshot({"state": "two"})
        self.assertNotEqual(first["snapshot_id"], second["snapshot_id"])
        self.assertEqual(first["through_revision"], second["through_revision"])

    def test_partial_publish_can_be_retried_after_comment_outage(self) -> None:
        self.client.fail_next_comment = True
        with self.assertRaises(GitHubApiError):
            self.publish_assignment(assignment_packet())

        self.assertEqual(len(self.adapter.read_events()), 1)
        self.assertIn(
            (PROJECT_REPOSITORY, ".madk/assignments/asg_123456789abc.json"),
            self.client.files,
        )
        self.assertEqual(
            self.adapter.get_assignment_packet(ISSUE_REF, "asg_123456789abc"),
            assignment_packet(),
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

    def test_checklist_bound_to_original_packet(self) -> None:
        from pathlib import Path

        import jsonschema

        packet = assignment_packet()
        packet["acceptance_criteria"] = ["One", "Two", "Two"]
        config = project_config()
        config["policies"]["dispatch"]["outcomes"][ISSUE_REF]["acceptance_criteria"] = (
            packet["acceptance_criteria"]
        )
        self.adapter.client.files[PROJECT_REPOSITORY, ".madk/project.json"] = GitHubFile(
            json.dumps(config), "checklist-baseline"
        )
        rows = self.publish_assignment(packet)["acceptance_checklist"]
        self.assertEqual(rows, [
            {"id": f"ac-{i}", "description": text, "passes": False}
            for i, text in enumerate(packet["acceptance_criteria"], 1)
        ])
        root = Path(__file__).parents[1] / "schemas"
        schema = json.loads((root / "acceptance-checklist.schema.json").read_text())
        jsonschema.validate(rows, schema)
        for name in ("handoff-report", "delivery-report", "worker-delivery"):
            report_schema = json.loads((root / f"{name}.schema.json").read_text())
            self.assertEqual(report_schema["properties"]["acceptance_checklist"],
                             {k: v for k, v in schema.items() if k not in ("$schema", "title")})
        self.register_worker_session()
        before = self.adapter.read_events()
        for invalid in (
            None, [], rows[:-1], rows[::-1], rows + [rows[0]],
            [dict(rows[0], id="ac-2"), *rows[1:]],
            [dict(rows[0], description="easier"), *rows[1:]],
            [dict(rows[0], passes=1), *rows[1:]],
            [dict(rows[0], extra=True), *rows[1:]],
        ):
            with self.subTest(invalid=invalid), self.assertRaises(PolicyViolation):
                self.publish_handoff(dict(handoff_report(), acceptance_checklist=invalid))
        self.assertEqual(before, self.adapter.read_events())
        rows[1]["passes"] = True
        doc = dict(handoff_report(), acceptance_checklist=rows,
                   next_steps=["Run CLI"], known_pitfalls=["Use a fresh checkout"])
        jsonschema.validate(doc, json.loads((root / "handoff-report.schema.json").read_text()))
        self.publish_handoff(doc)
        self.assertEqual(self.adapter.get_handoff_report(doc["handoff_id"]), doc)

    def test_invalid_handoff_notes(self) -> None:
        from madk_core.github_adapter import _validate_handoff_report

        for key in ("next_steps", "known_pitfalls"):
            for invalid in (None, "text", [""], ["   "], [True]):
                with self.assertRaisesRegex(PolicyViolation, key):
                    _validate_handoff_report(dict(handoff_report(), **{key: invalid}))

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

    def test_issue_160_handoff_checks_project_code_but_comments_on_business_issue(self):
        # Only the project repository has this commit, branch and comparison.
        self.client.code_repository = PROJECT_REPOSITORY
        packet = assignment_packet() | {"delivery_repository": PROJECT_REPOSITORY}
        self.publish_assignment(packet)
        result = self.publish_handoff()
        self.assertTrue(result["checkpoint_branch_verified"])
        self.assertEqual(result["issue_ref"], ISSUE_REF)
        self.assertEqual(len(self.client.comments), 2)
        self.assertEqual(self.client.compare_calls, [
            f"/repos/{PROJECT_REPOSITORY}/compare/{CHECKPOINT_SHA}...{CHECKPOINT_SHA}"
        ])
        self.assertEqual(self.adapter.read_events()[-1]["event_type"], "assignment.handed_off")
        self.assertEqual(self.publish_handoff()["event_revision"], result["event_revision"])

    def test_legacy_packet_preserves_issue_422_without_creating_handoff(self):
        self.client.code_repository = PROJECT_REPOSITORY
        self.publish_assignment()
        with self.assertRaises(GitHubApiError) as error:
            self.publish_handoff()
        self.assertEqual(error.exception.status_code, 422)
        self.assertEqual(len(self.client.comments), 1)
        self.assertEqual(self.adapter.read_events()[-1]["event_type"], "session.registered")

    def test_delivery_repository_rejected_before_assignment_writes(self):
        before = self.client.put_count
        for repo in ("outside/other", "acme/..", "bad/path/name", "", None, 123):
            with self.subTest(repo=repo), self.assertRaises(PolicyViolation):
                self.publish_assignment(assignment_packet() | {"delivery_repository": repo})
        self.assertEqual(self.client.put_count, before)

    def test_worker_cannot_redirect_checkpoint_or_fall_back_to_issue_repository(self):
        self.publish_assignment(assignment_packet() | {"delivery_repository": PROJECT_REPOSITORY})
        with self.assertRaisesRegex(PolicyViolation, "delivery_repository"):
            self.publish_handoff(handoff_report() | {"delivery_repository": BUSINESS_REPOSITORY})
        with self.assertRaisesRegex(NotFoundError, "project-madk/commits/"):
            self.publish_handoff()
        self.assertEqual(len(self.client.comments), 1)
        self.assertEqual(self.adapter.read_events()[-1]["event_type"], "session.registered")

    def test_cross_repo_compare_must_still_prove_ancestry(self):
        self.allow_business_repositories("acme/second")
        self.client.code_repository = "acme/second"
        self.publish_assignment(assignment_packet() | {"delivery_repository": "acme/second"})
        self.client.compare_status = "diverged"
        self.client.branch_head_sha = "b" * 40
        with self.assertRaises(PolicyViolation):
            self.publish_handoff()
        self.assertEqual(len(self.client.comments), 1)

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

    def test_installation_token_fails_closed_without_broker_verified_identity(self) -> None:
        self.client.user_api_error = GitHubApiError(
            "installation token cannot read /user", status_code=403, path="/user"
        )

        with self.assertRaisesRegex(PolicyViolation, "broker-verified"):
            self.adapter.register_session(
                "session-app-worker",
                actor_credential=INSTALLATION_CREDENTIAL,
                actor_id="worker-installation",
            )

        self.assertEqual(self.client.put_count, 0)
        self.assertNotIn(
            (PROJECT_REPOSITORY, ".madk/sessions/session-app-worker.json"),
            self.client.files,
        )
        self.assertEqual([path for path, _ in self.client.get_json_calls], ["/user"])

    def test_github_app_installation_token_uses_broker_verified_identity(self) -> None:
        self.client.user_api_error = GitHubApiError(
            "installation token cannot read /user", status_code=403, path="/user"
        )
        adapter = self.make_installation_adapter()

        actor, _ = adapter._authenticate_actor(
            INSTALLATION_CREDENTIAL, "worker-installation"
        )

        self.assertEqual(actor["agent_id"], "worker-installation")
        self.assertEqual(actor["authenticated_identity_type"], "installation")
        self.assertEqual(actor["authenticated_identity_id"], 987654)
        self.assertEqual([path for path, _ in self.client.get_json_calls], ["/user"])

    def test_github_app_installation_token_uses_broker_identity_after_user_endpoint_404(self) -> None:
        self.client.user_api_error = GitHubApiError(
            "installation token cannot read /user", status_code=404, path="/user"
        )
        adapter = self.make_installation_adapter()

        actor, _ = adapter._authenticate_actor(
            INSTALLATION_CREDENTIAL, "worker-installation"
        )

        self.assertEqual(actor["authenticated_identity_type"], "installation")
        self.assertEqual(actor["authenticated_identity_id"], 987654)

    def test_installation_adapter_rejects_invalid_broker_verified_identity(self) -> None:
        for invalid_id in (True, False, 0, -1, "987654", 987654):
            with self.subTest(installation_id=invalid_id):
                with self.assertRaises(ValueError):
                    GitHubProjectAdapter(
                        self.client,
                        PROJECT_REPOSITORY,
                        broker_verified_installation_id=invalid_id,
                    )

    def test_malformed_successful_user_response_does_not_fall_back_to_broker_identity(self) -> None:
        self.client.authenticated_user = None
        adapter = self.make_installation_adapter()

        with self.assertRaisesRegex(PolicyViolation, "invalid authenticated user payload"):
            adapter._authenticate_actor(
                INSTALLATION_CREDENTIAL, "worker-installation"
            )

    def test_installation_context_rejects_user_bound_token_identity_mismatch(self) -> None:
        adapter = self.make_installation_adapter()

        with self.assertRaisesRegex(PolicyViolation, "authenticated as a GitHub user"):
            adapter._authenticate_actor(
                INSTALLATION_CREDENTIAL, "worker-installation"
            )

    def test_expired_or_invalid_token_401_is_not_treated_as_installation_identity(self) -> None:
        self.client.user_api_error = GitHubApiError(
            "Bad credentials", status_code=401, path="/user"
        )
        adapter = self.make_installation_adapter()

        with self.assertRaises(GitHubApiError) as caught:
            adapter._authenticate_actor(
                INSTALLATION_CREDENTIAL, "worker-installation"
            )

        self.assertEqual(caught.exception.status_code, 401)
        self.assertEqual([path for path, _ in self.client.get_json_calls], ["/user"])

    def test_github_app_installation_session_registration_persists_broker_identity(self) -> None:
        self.client.user_api_error = GitHubApiError(
            "installation token cannot read /user", status_code=403, path="/user"
        )
        adapter = self.make_installation_adapter()

        result = adapter.register_session(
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
            f"<!-- madk:assignment:{packet['assignment_id']} -->\n"
            "## MADK Assignment Packet\n\n"
            f"~~~json\n{payload}\n~~~\n"
        )
        with self.assertRaises(ConflictError):
            self.publish_assignment(packet)


    def test_get_parent_issue_returns_fully_qualified_cross_repository_parent(self) -> None:
        self.allow_business_repositories("acme/frontend")
        self.client.parent_issue = {
            "id": 1300,
            "number": 7,
            "title": "Frontend parent",
            "state": "open",
            "repository_url": "https://api.github.com/repos/acme/frontend",
        }

        parent = self.adapter.get_parent_issue(ISSUE_REF)

        self.assertIsNotNone(parent)
        self.assertEqual(parent["issue_ref"], "acme/frontend#7")
        self.assertEqual(parent["number"], 7)

    def test_get_parent_issue_supports_cross_organization_parent_when_allowlisted(self) -> None:
        self.allow_business_repositories("design-org/design-system")
        self.client.parent_issue = {
            "id": 1400,
            "number": 4,
            "title": "Design parent",
            "state": "open",
            "repository_url": "https://api.github.com/repos/design-org/design-system",
        }

        parent = self.adapter.get_parent_issue(ISSUE_REF)

        self.assertEqual(parent["issue_ref"], "design-org/design-system#4")

    def test_get_parent_issue_returns_none_for_github_404(self) -> None:
        self.client.parent_lookup_error = NotFoundError("Parent not found")

        self.assertIsNone(self.adapter.get_parent_issue(ISSUE_REF))

    def test_get_parent_issue_rejects_repository_outside_project_allowlist(self) -> None:
        self.client.parent_issue = {
            "id": 1500,
            "number": 5,
            "title": "Unmanaged parent",
            "state": "open",
            "repository_url": "https://api.github.com/repos/outside-org/private",
        }

        with self.assertRaises(PolicyViolation):
            self.adapter.get_parent_issue(ISSUE_REF)

    def test_get_parent_issue_rejects_malformed_repository_metadata(self) -> None:
        self.client.parent_issue = {"id": 1500, "number": 5, "title": "Missing repo URL"}

        with self.assertRaises(PolicyViolation):
            self.adapter.get_parent_issue(ISSUE_REF)

    def test_list_sub_issues_returns_fully_qualified_cross_repository_children(self) -> None:
        self.allow_business_repositories("design-org/design-system")
        self.client.sub_issues = [
            {
                "id": 1600,
                "number": 13,
                "title": "Backend child",
                "state": "open",
                "repository_url": "https://api.github.com/repos/acme/business",
            },
            {
                "id": 1601,
                "number": 4,
                "title": "Design child",
                "state": "open",
                "repository_url": "https://api.github.com/repos/design-org/design-system",
            },
        ]

        children = self.adapter.list_sub_issues(ISSUE_REF)

        self.assertEqual(
            [child["issue_ref"] for child in children],
            ["acme/business#13", "design-org/design-system#4"],
        )
        self.assertEqual(
            self.client.get_json_calls[-1],
            (
                f"/repos/{BUSINESS_REPOSITORY}/issues/12/sub_issues",
                {"per_page": 100, "page": 1},
            ),
        )

    def test_list_sub_issues_rejects_child_outside_project_allowlist(self) -> None:
        self.client.sub_issues = [
            {
                "id": 1700,
                "number": 9,
                "title": "Unmanaged child",
                "state": "open",
                "repository_url": "https://api.github.com/repos/outside-org/private",
            }
        ]

        with self.assertRaises(PolicyViolation):
            self.adapter.list_sub_issues(ISSUE_REF)

    def test_list_sub_issues_rejects_malformed_child_payload(self) -> None:
        self.client.sub_issues = [{"id": 1800, "number": 10, "title": "Missing repository"}]

        with self.assertRaises(PolicyViolation):
            self.adapter.list_sub_issues(ISSUE_REF)

    def test_list_sub_issues_rejects_pull_request_payloads(self) -> None:
        self.client.sub_issues = [
            {
                "id": 1900,
                "number": 11,
                "title": "Not an Issue",
                "state": "open",
                "repository_url": "https://api.github.com/repos/acme/business",
                "pull_request": {"url": "https://api.github.com/repos/acme/business/pulls/11"},
            }
        ]

        with self.assertRaises(PolicyViolation):
            self.adapter.list_sub_issues(ISSUE_REF)



if __name__ == "__main__":
    unittest.main()
