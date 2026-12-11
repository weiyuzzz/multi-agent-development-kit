from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
import warnings
from datetime import datetime, timezone
from urllib.parse import quote
from typing import Any

import pytest

from madk_core.errors import PolicyViolation
from madk_core.github_adapter import GitHubProjectAdapter
from madk_core.github_client import GitHubClient


_CONFIRMATION = "I_APPROVE_DISPOSABLE_REPOSITORY_MUTATIONS"
_PROTECTED_REPOSITORIES = {"weiyuzzz/multi-agent-development-kit"}
_REQUIRED_ENV = (
    "MADK_LIVE_GITHUB_TOKEN",
    "MADK_LIVE_PROJECT_REPOSITORY",
    "MADK_LIVE_BUSINESS_REPOSITORY",
    "MADK_LIVE_APPROVED_REPOSITORIES",
    "MADK_LIVE_CONFIRM",
    "MADK_LIVE_LEADER_CREDENTIAL",
    "MADK_LIVE_WORKER_CREDENTIAL",
)


def _required_environment() -> dict[str, str]:
    if not os.environ.get("MADK_LIVE_GITHUB_TOKEN"):
        pytest.skip("Live GitHub acceptance is opt-in; MADK_LIVE_GITHUB_TOKEN is not set.")

    missing = [name for name in _REQUIRED_ENV if not os.environ.get(name)]
    if missing:
        pytest.fail("Live GitHub acceptance is partially configured; missing: " + ", ".join(missing))

    values = {name: os.environ[name].strip() for name in _REQUIRED_ENV}
    if values["MADK_LIVE_CONFIRM"] != _CONFIRMATION:
        pytest.fail("Live GitHub writes require the exact disposable-repository confirmation value.")

    project_repository = values["MADK_LIVE_PROJECT_REPOSITORY"]
    business_repository = values["MADK_LIVE_BUSINESS_REPOSITORY"]
    for name, repository in (
        ("MADK_LIVE_PROJECT_REPOSITORY", project_repository),
        ("MADK_LIVE_BUSINESS_REPOSITORY", business_repository),
    ):
        if not re.fullmatch(r"[^/\s]+/[^/\s]+", repository):
            pytest.fail(f"{name} must use owner/name format.")
        if repository.casefold() in _PROTECTED_REPOSITORIES:
            pytest.fail(f"{name} points at a protected MADK Toolkit repository; refusing live writes.")

    if project_repository.casefold() == business_repository.casefold():
        pytest.fail("Project MADK and Business fixture repositories must be different repositories.")

    approved = {
        item.strip().casefold()
        for item in values["MADK_LIVE_APPROVED_REPOSITORIES"].split(",")
        if item.strip()
    }
    expected = {project_repository.casefold(), business_repository.casefold()}
    if approved != expected:
        pytest.fail(
            "MADK_LIVE_APPROVED_REPOSITORIES must contain exactly the Project MADK and Business "
            "fixture repositories; wildcards and extra repositories are not accepted."
        )
    return values


def _repo_path(repository: str) -> str:
    owner, name = repository.split("/", 1)
    return f"{quote(owner, safe='')}/{quote(name, safe='')}"


def _load_json_fixture(client: GitHubClient, repository: str, path: str, *, ref: str | None = None) -> dict[str, Any]:
    try:
        remote = client.get_contents(repository, path, ref=ref)
    except Exception as exc:
        pytest.fail(f"Required live-fixture marker {repository}/{path} could not be read ({type(exc).__name__}).")
    try:
        value = json.loads(remote.content)
    except json.JSONDecodeError:
        pytest.fail(f"Live-fixture marker {repository}/{path} is not valid JSON.")
    if not isinstance(value, dict):
        pytest.fail(f"Live-fixture marker {repository}/{path} must contain a JSON object.")
    return value


def _agent(
    registry: dict[str, Any],
    *,
    agent_id: str,
    credential: str | None,
    github_user_id: int,
    expected_status: str,
) -> dict[str, Any]:
    matches = [
        item for item in registry.get("agents", [])
        if isinstance(item, dict) and item.get("agent_id") == agent_id
    ]
    if len(matches) != 1:
        pytest.fail(f"Fixture Agent Registry must contain exactly one entry for {agent_id!r}.")
    result = matches[0]
    if result.get("status") != expected_status:
        pytest.fail(f"Fixture Agent {agent_id!r} must have status {expected_status!r}.")
    if result.get("github_user_id") != github_user_id:
        pytest.fail(f"Fixture Agent {agent_id!r} must be bound to the authenticated GitHub user ID.")
    if credential is not None:
        digest = hashlib.sha256(credential.encode("utf-8")).hexdigest()
        if result.get("credential_sha256") != digest:
            pytest.fail(f"The private credential supplied for Agent {agent_id!r} does not match its stored digest.")
    return result


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _cleanup(client: GitHubClient, business_repository: str, issue_number: int | None, comment_ids: set[int]) -> None:
    repo_path = _repo_path(business_repository)
    for comment_id in sorted(comment_ids):
        try:
            client.request_json("DELETE", f"/repos/{repo_path}/issues/comments/{comment_id}")
        except Exception as exc:  # Cleanup must not hide the original test failure.
            warnings.warn(f"Could not remove temporary duplicate/conflict comment {comment_id} ({type(exc).__name__}).")
    if issue_number is not None:
        try:
            client.request_json(
                "PATCH",
                f"/repos/{repo_path}/issues/{issue_number}",
                payload={"state": "closed"},
            )
        except Exception as exc:  # The issue is already a disposable test artifact.
            warnings.warn(f"Could not close disposable live-test Issue #{issue_number} ({type(exc).__name__}).")


@pytest.mark.live
def test_real_github_leader_worker_assignment_handoff_and_reconciliation() -> None:
    """Opt-in E2E test. Writes only to two explicitly approved disposable repositories."""
    env = _required_environment()
    project_repository = env["MADK_LIVE_PROJECT_REPOSITORY"]
    business_repository = env["MADK_LIVE_BUSINESS_REPOSITORY"]
    project_branch = os.environ.get("MADK_LIVE_PROJECT_BRANCH") or None
    leader_id = os.environ.get("MADK_LIVE_LEADER_AGENT_ID", "live-leader")
    worker_id = os.environ.get("MADK_LIVE_WORKER_AGENT_ID", "live-worker")
    disabled_worker_id = os.environ.get("MADK_LIVE_DISABLED_AGENT_ID", "live-disabled-worker")

    client = GitHubClient(env["MADK_LIVE_GITHUB_TOKEN"], timeout=30.0)
    user = client.get_json("/user")
    github_user_id = user.get("id") if isinstance(user, dict) else None
    if isinstance(github_user_id, bool) or not isinstance(github_user_id, int):
        pytest.fail("The live GitHub token must authenticate as a user-bound token with a numeric user ID.")

    project_metadata = client.get_json(f"/repos/{_repo_path(project_repository)}")
    business_metadata = client.get_json(f"/repos/{_repo_path(business_repository)}")
    if project_metadata.get("private") is not True or business_metadata.get("private") is not True:
        pytest.fail("Both live fixture repositories must be private repositories.")

    project_marker = _load_json_fixture(
        client, project_repository, ".madk/live-test-fixture.json", ref=project_branch
    )
    if (
        project_marker.get("fixture_type") != "madk-live-project-fixture"
        or project_marker.get("project_repository") != project_repository
        or project_marker.get("business_repository") != business_repository
        or project_marker.get("allow_mutations") is not True
    ):
        pytest.fail("Project fixture marker does not match the explicitly approved repositories.")

    business_marker = _load_json_fixture(
        client, business_repository, ".madk-live-test-fixture.json"
    )
    if (
        business_marker.get("fixture_type") != "madk-live-business-fixture"
        or business_marker.get("project_repository") != project_repository
        or business_marker.get("business_repository") != business_repository
    ):
        pytest.fail("Business fixture marker does not match the explicitly approved repositories.")

    adapter = GitHubProjectAdapter(
        client,
        project_repository,
        project_branch=project_branch,
    )
    config = adapter.load_project_config()
    with pytest.raises(PolicyViolation, match="not allowed"):
        adapter.get_issue("unapproved-owner/not-in-allowlist#1")
    registry = adapter.load_agents_registry()
    if business_repository.casefold() not in {
        item["full_name"].casefold() for item in config["repositories"]
    }:
        pytest.fail("The Business fixture repository is not in the Project MADK allowlist.")

    leader_credential = env["MADK_LIVE_LEADER_CREDENTIAL"]
    worker_credential = env["MADK_LIVE_WORKER_CREDENTIAL"]
    _agent(
        registry,
        agent_id=leader_id,
        credential=leader_credential,
        github_user_id=github_user_id,
        expected_status="enabled",
    )
    _agent(
        registry,
        agent_id=worker_id,
        credential=worker_credential,
        github_user_id=github_user_id,
        expected_status="enabled",
    )
    _agent(
        registry,
        agent_id=disabled_worker_id,
        credential=None,
        github_user_id=github_user_id,
        expected_status="disabled",
    )
    if len({
        next(item["credential_sha256"] for item in registry["agents"] if item["agent_id"] == agent_id)
        for agent_id in (leader_id, worker_id, disabled_worker_id)
    }) != 3:
        pytest.fail("Leader, Worker, and disabled fixture Agent credentials must have unique digests.")

    handoff_branch = business_marker.get("handoff_branch")
    checkpoint_sha = business_marker.get("checkpoint_commit")
    diverged_checkpoint_sha = business_marker.get("diverged_checkpoint_commit")
    if not isinstance(handoff_branch, str) or not handoff_branch.startswith("madk-live/"):
        pytest.fail("Business fixture must provide a dedicated madk-live/* handoff branch.")
    for label, sha in (
        ("checkpoint_commit", checkpoint_sha),
        ("diverged_checkpoint_commit", diverged_checkpoint_sha),
    ):
        if not isinstance(sha, str) or not re.fullmatch(r"(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})", sha):
            pytest.fail(f"Business fixture {label} must be a full Git commit SHA.")

    business_path = _repo_path(business_repository)
    branch_info = client.get_json(
        f"/repos/{business_path}/branches/{quote(handoff_branch, safe='/')}"
    )
    branch_head_sha = branch_info.get("commit", {}).get("sha")
    if not isinstance(branch_head_sha, str):
        pytest.fail("GitHub did not return the live fixture handoff branch head.")
    checkpoint_commit = client.get_json(
        f"/repos/{business_path}/commits/{quote(checkpoint_sha, safe='')}"
    )
    diverged_commit = client.get_json(
        f"/repos/{business_path}/commits/{quote(diverged_checkpoint_sha, safe='')}"
    )
    if checkpoint_commit.get("sha", "").lower() != checkpoint_sha.lower():
        pytest.fail("Fixture checkpoint SHA does not resolve to the expected commit.")
    if diverged_commit.get("sha", "").lower() != diverged_checkpoint_sha.lower():
        pytest.fail("Fixture diverged checkpoint SHA does not resolve to the expected commit.")

    valid_comparison = client.get_json(
        f"/repos/{business_path}/compare/{quote(branch_head_sha, safe='')}...{quote(checkpoint_sha, safe='')}"
    )
    if valid_comparison.get("status") != "behind":
        pytest.fail("Fixture checkpoint_commit must be an ancestor of the handoff branch head (compare status 'behind').")
    invalid_comparison = client.get_json(
        f"/repos/{business_path}/compare/{quote(branch_head_sha, safe='')}...{quote(diverged_checkpoint_sha, safe='')}"
    )
    if invalid_comparison.get("status") != "diverged":
        pytest.fail("Fixture diverged_checkpoint_commit must be outside the handoff branch ancestry (compare status 'diverged').")

    run_id = uuid.uuid4().hex[:16]
    issue_number: int | None = None
    temporary_comment_ids: set[int] = set()
    try:
        issue = client.post_json(
            f"/repos/{business_path}/issues",
            {
                "title": f"[MADK live acceptance] {run_id}",
                "body": (
                    "Disposable Issue created by the opt-in MADK live integration test. "
                    "It will be closed automatically after the test. Do not use this repository for production work."
                ),
            },
        )
        issue_number = issue.get("number")
        if isinstance(issue_number, bool) or not isinstance(issue_number, int):
            pytest.fail("GitHub did not return a numeric Issue number for the disposable live test.")

        issue_ref = f"{business_repository}#{issue_number}"
        adapter.get_issue(issue_ref, allow_closed=False)

        session_id = f"live-session-{run_id}"
        session_result = adapter.register_session(
            session_id,
            actor_credential=worker_credential,
            actor_id=worker_id,
        )
        assert session_result["created"] is True

        packet = {
            "schema_version": "1.0",
            "assignment_id": f"asg_live_{run_id}",
            "project_id": config["project_id"],
            "issue_ref": issue_ref,
            "assignment_type": "active",
            "goal": "Validate the real GitHub Assignment and Handoff lifecycle.",
            "scope": ["disposable live acceptance only"],
            "out_of_scope": ["production source changes"],
            "acceptance_criteria": ["The adapter persists the Assignment and Handoff and reconciles their Issue markers."],
            "dependencies": [],
            "points": 1,
            "branch": handoff_branch,
            "tests": ["MADK live GitHub integration acceptance; no product test is claimed."],
            "delivery": ["Persist the synthetic handoff report and verify reconciliation."],
            "reserved_continuation_authorized": False,
            "preferred_worker_agent_id": worker_id,
            "created_by_leader": leader_id,
        }

        with pytest.raises(PolicyViolation):
            adapter.register_session(
                f"invalid-session-{run_id}",
                actor_credential="invalid-live-agent-credential",
            )
        with pytest.raises(PolicyViolation):
            adapter.publish_assignment(
                packet,
                actor_credential=worker_credential,
                actor_id=worker_id,
            )

        wrong_project_packet = dict(
            packet,
            assignment_id=f"asg_wrong_project_{run_id}",
            project_id="not-" + config["project_id"],
        )
        with pytest.raises(PolicyViolation, match="project_id"):
            adapter.publish_assignment(
                wrong_project_packet,
                actor_credential=leader_credential,
                actor_id=leader_id,
            )

        disabled_worker_packet = dict(
            packet,
            assignment_id=f"asg_disabled_worker_{run_id}",
            preferred_worker_agent_id=disabled_worker_id,
        )
        with pytest.raises(PolicyViolation, match="disabled"):
            adapter.publish_assignment(
                disabled_worker_packet,
                actor_credential=leader_credential,
                actor_id=leader_id,
            )

        first_assignment = adapter.publish_assignment(
            packet,
            actor_credential=leader_credential,
            actor_id=leader_id,
        )
        assert first_assignment["comment_created"] is True
        second_assignment = adapter.publish_assignment(
            packet,
            actor_credential=leader_credential,
            actor_id=leader_id,
        )
        assert second_assignment["comment_created"] is False
        assert second_assignment["comment_id"] == first_assignment["comment_id"]
        assert adapter.get_assignment_packet(issue_ref, packet["assignment_id"]) == packet

        handoff_template = {
            "schema_version": "1.0",
            "handoff_id": f"handoff_live_{run_id}",
            "assignment_id": packet["assignment_id"],
            "project_id": config["project_id"],
            "issue_ref": issue_ref,
            "from_session_id": session_id,
            "branch": handoff_branch,
            "checkpoint_commit": checkpoint_sha,
            "checkpoint_pushed": True,
            "completed": ["Created the disposable checkpoint commits."],
            "remaining": [],
            "changed_files": [".madk-live-fixture/checkpoint.txt"],
            "tests_run": [{
                "command": "fixture-only synthetic handoff",
                "result": "not_run",
                "notes": "This payload tests adapter validation; it does not claim a product test was executed.",
            }],
            "blockers": [],
            "quota_observation_id": None,
            "created_at": _timestamp(),
        }

        with pytest.raises(PolicyViolation, match="not the Worker assigned"):
            adapter.publish_handoff(
                handoff_template,
                actor_credential=leader_credential,
                actor_id=leader_id,
            )

        invalid_checkpoint_report = dict(
            handoff_template,
            handoff_id=f"handoff_invalid_checkpoint_{run_id}",
            checkpoint_commit=diverged_checkpoint_sha,
        )
        with pytest.raises(PolicyViolation, match="not reachable"):
            adapter.publish_handoff(
                invalid_checkpoint_report,
                actor_credential=worker_credential,
                actor_id=worker_id,
            )

        handoff_result = adapter.publish_handoff(
            handoff_template,
            actor_credential=worker_credential,
            actor_id=worker_id,
        )
        assert handoff_result["checkpoint_verified"] is True
        assert handoff_result["checkpoint_branch_verified"] is True
        assert handoff_result["branch_compare_status"] == "behind"
        assert adapter.get_handoff_report(handoff_template["handoff_id"]) == handoff_template

        events = adapter.read_events()
        assert any(
            event.get("event_type") == "session.registered"
            and event.get("aggregate_id") == session_id
            for event in events
        )
        assert any(
            event.get("event_type") == "assignment.created"
            and event.get("aggregate_id") == packet["assignment_id"]
            for event in events
        )
        assert any(
            event.get("event_type") == "assignment.handed_off"
            and isinstance(event.get("payload"), dict)
            and event["payload"].get("handoff_id") == handoff_template["handoff_id"]
            for event in events
        )

        assignment_marker = f"<!-- madk:assignment:{packet['assignment_id']} -->"
        assignment_comment = next(
            comment for comment in adapter.list_issue_comments(issue_ref)
            if assignment_marker in comment.get("body", "")
        )

        duplicate = client.post_json(
            f"/repos/{business_path}/issues/{issue_number}/comments",
            {"body": assignment_comment["body"]},
        )
        duplicate_id = duplicate.get("id")
        if isinstance(duplicate_id, int):
            temporary_comment_ids.add(duplicate_id)
        duplicate_audit = adapter.reconcile_issue_comments(issue_ref)
        assignment_audit = next(item for item in duplicate_audit["markers"] if item["marker"] == assignment_marker)
        assert duplicate_audit["status"] == "duplicates"
        assert assignment_audit["status"] == "duplicate"
        assert duplicate_id in assignment_audit["duplicate_comment_ids"]

        conflict_body = assignment_comment["body"].replace(
            packet["goal"], packet["goal"] + " (deliberate fixture conflict)", 1
        )
        assert conflict_body != assignment_comment["body"]
        conflict = client.post_json(
            f"/repos/{business_path}/issues/{issue_number}/comments",
            {"body": conflict_body},
        )
        conflict_id = conflict.get("id")
        if isinstance(conflict_id, int):
            temporary_comment_ids.add(conflict_id)
        conflict_audit = adapter.reconcile_issue_comments(issue_ref)
        conflict_assignment_audit = next(item for item in conflict_audit["markers"] if item["marker"] == assignment_marker)
        assert conflict_audit["status"] == "conflicts"
        assert conflict_assignment_audit["status"] == "conflict"
        assert conflict_id in conflict_assignment_audit["conflicting_comment_ids"]

        for comment_id in sorted(temporary_comment_ids):
            client.request_json("DELETE", f"/repos/{business_path}/issues/comments/{comment_id}")
        temporary_comment_ids.clear()
        final_audit = adapter.reconcile_issue_comments(issue_ref)
        assert final_audit["status"] == "clean"
        assert final_audit["counts"]["clean"] == 2
        assert final_audit["mutations_performed"] == 0
    finally:
        _cleanup(client, business_repository, issue_number, temporary_comment_ids)
