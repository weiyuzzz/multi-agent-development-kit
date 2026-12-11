"""GitHub-backed Project MADK adapter for Issues, events, and handoff artifacts."""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any
from urllib.parse import quote

from .config import validate_project_config
from .errors import ConflictError, NotFoundError, PolicyViolation
from .github_client import GitHubApiError, GitHubClient, GitHubConflictError
from .identity import resolve_authenticated_agent, validate_agents_registry
from .issue_ref import validate_issue_ref
from .models import OwnershipEvent

_EVENT_PATH = ".madk/events/events.jsonl"
_MAX_EVENT_LOG_BYTES = 900_000
_MAX_CONTENTS_RETRIES = 5
_MAX_COMMENT_PAGES = 100
_POINTS = {1, 2, 3, 5, 8, 13}
_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")
_COMMIT_PATTERN = re.compile(r"^[0-9a-fA-F]{7,64}$")
_JSON_FENCE = re.compile(r"~~~json\s*(.*?)\s*~~~", re.DOTALL)


class GitHubProjectAdapter:
    """Read and persist MADK project workflow artifacts through GitHub REST.

    The Project MADK Repository is the authority for ownership events. Business
    repositories remain the authority for Issues and pushed checkpoint commits.
    """

    def __init__(
        self,
        client: GitHubClient,
        project_repository: str,
        *,
        project_branch: str | None = None,
        config_path: str | None = None,
        agents_path: str | None = None,
        max_conflict_retries: int = _MAX_CONTENTS_RETRIES,
    ) -> None:
        self.client = client
        self.project_repository = _validate_repository_name(project_repository)
        self.project_branch = project_branch
        self.config_path = config_path
        self.agents_path = agents_path
        if max_conflict_retries < 1:
            raise ValueError("max_conflict_retries must be at least one")
        self.max_conflict_retries = max_conflict_retries

    def load_project_config(self) -> dict[str, Any]:
        candidates = [self.config_path] if self.config_path else [
            ".madk/project.yml",
            ".madk/project.yaml",
            ".madk/project.json",
        ]
        last_error: Exception | None = None
        for path in candidates:
            if not path:
                continue
            try:
                remote_file = self.client.get_contents(
                    self.project_repository, path, ref=self.project_branch
                )
            except NotFoundError as exc:
                last_error = exc
                continue
            config = _parse_document(remote_file.content, path)
            errors = validate_project_config(config)
            if errors:
                raise PolicyViolation(
                    "Invalid Project MADK configuration: " + "; ".join(errors)
                )
            return config
        raise NotFoundError(
            f"No Project MADK configuration found in {self.project_repository}"
        ) from last_error

    def load_agents_registry(self) -> dict[str, Any]:
        candidates = [self.agents_path] if self.agents_path else [
            ".madk/agents.yml",
            ".madk/agents.yaml",
            ".madk/agents.json",
        ]
        last_error: Exception | None = None
        for path in candidates:
            if not path:
                continue
            try:
                remote_file = self.client.get_contents(
                    self.project_repository, path, ref=self.project_branch
                )
            except NotFoundError as exc:
                last_error = exc
                continue
            registry = _parse_document(remote_file.content, path)
            errors = validate_agents_registry(registry)
            if errors:
                raise PolicyViolation(
                    "Invalid Project Agent Registry: " + "; ".join(errors)
                )
            return registry
        raise PolicyViolation(
            "Authenticated writes require a Project Agent Registry at .madk/agents.yml "
            "(or .yaml/.json). Register each enabled Agent before dispatch."
        ) from last_error

    def _authenticate_actor(
        self,
        actor_credential: str,
        asserted_actor_id: str | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        registry = self.load_agents_registry()
        try:
            github_user = self.client.get_json("/user")
        except NotFoundError:
            github_user = None
        except GitHubApiError as exc:
            if exc.status_code not in {403, 404}:
                raise
            github_user = None

        if isinstance(github_user, dict):
            github_identity = {
                "type": "user",
                "id": github_user.get("id"),
                "login": github_user.get("login"),
            }
        else:
            installation = self.client.get_json("/installation")
            if not isinstance(installation, dict):
                raise PolicyViolation(
                    "GitHub did not return a valid authenticated user or App installation"
                )
            github_identity = {
                "type": "installation",
                "id": installation.get("id"),
            }

        actor = resolve_authenticated_agent(registry, github_identity, actor_credential)
        if asserted_actor_id is not None and asserted_actor_id != actor["agent_id"]:
            raise PolicyViolation(
                "The supplied --actor-id does not match the authenticated Agent"
            )
        return actor, registry

    def _registered_agent(
        self, registry: dict[str, Any], agent_id: str
    ) -> dict[str, Any]:
        for agent in registry["agents"]:
            if agent["agent_id"] == agent_id:
                if agent["status"] != "enabled":
                    raise PolicyViolation(f"Agent {agent_id} is disabled in this project")
                return agent
        raise PolicyViolation(f"Agent {agent_id} is not registered in this project")

    def register_session(
        self,
        session_id: str,
        *,
        actor_credential: str,
        actor_id: str | None = None,
    ) -> dict[str, Any]:
        _validate_id(session_id, "session_id")
        config = self.load_project_config()
        actor, _ = self._authenticate_actor(actor_credential, actor_id)
        session_path = f".madk/sessions/{session_id}.json"

        existing: dict[str, Any] | None = None
        try:
            existing_file = self.client.get_contents(
                self.project_repository, session_path, ref=self.project_branch
            )
        except NotFoundError:
            existing_file = None
        if existing_file is not None:
            try:
                existing = json.loads(existing_file.content)
            except json.JSONDecodeError as exc:
                raise PolicyViolation(
                    f"Stored Session {session_id} is invalid JSON"
                ) from exc
            if not isinstance(existing, dict):
                raise PolicyViolation(f"Stored Session {session_id} must be an object")
            expected = {
                "schema_version": "1.0",
                "project_id": config["project_id"],
                "session_id": session_id,
                "agent_id": actor["agent_id"],
                "account_id": actor["account_id"],
                "github_identity_type": actor["authenticated_identity_type"],
                "github_identity_id": actor["authenticated_identity_id"],
            }
            if any(existing.get(key) != value for key, value in expected.items()):
                raise ConflictError(
                    f"Session ID {session_id} is already registered to another Agent or project"
                )
            created_at = existing.get("created_at")
            try:
                _parse_datetime(created_at)
            except (TypeError, ValueError) as exc:
                raise PolicyViolation(
                    f"Stored Session {session_id} has no valid ISO 8601 created_at"
                ) from exc
        else:
            created_at = None

        event = OwnershipEvent.create(
            event_type="session.registered",
            project_id=config["project_id"],
            aggregate_type="session",
            aggregate_id=session_id,
            actor_id=actor["agent_id"],
            idempotency_key=f"session:{session_id}:registered",
            payload={
                "session_id": session_id,
                "agent_id": actor["agent_id"],
                "account_id": actor["account_id"],
                "github_identity_type": actor["authenticated_identity_type"],
                "github_identity_id": actor["authenticated_identity_id"],
            },
            occurred_at=created_at,
        )
        revision = self._append_event(event.to_dict())
        if existing is None:
            persisted_event = next(
                item for item in self.read_events()
                if item.get("idempotency_key") == f"session:{session_id}:registered"
            )
            session = {
                "schema_version": "1.0",
                "project_id": config["project_id"],
                "session_id": session_id,
                "agent_id": actor["agent_id"],
                "account_id": actor["account_id"],
                "github_identity_type": actor["authenticated_identity_type"],
                "github_identity_id": actor["authenticated_identity_id"],
                "created_at": persisted_event["occurred_at"],
            }
            self._write_immutable_json(
                session_path, session, f"Register MADK Session {session_id}"
            )
        else:
            session = existing

        return {
            "session_id": session_id,
            "agent_id": actor["agent_id"],
            "event_revision": revision,
            "session_path": session_path,
            "created": existing is None,
        }

    def _load_session_for_actor(
        self,
        session_id: str,
        *,
        project_id: str,
        actor: dict[str, Any],
    ) -> dict[str, Any]:
        _validate_id(session_id, "session_id")
        path = f".madk/sessions/{session_id}.json"
        try:
            remote_file = self.client.get_contents(
                self.project_repository, path, ref=self.project_branch
            )
        except NotFoundError as exc:
            raise PolicyViolation(
                f"Session {session_id} is not registered in this project"
            ) from exc
        try:
            session = json.loads(remote_file.content)
        except json.JSONDecodeError as exc:
            raise PolicyViolation(f"Stored Session {session_id} is invalid JSON") from exc
        if not isinstance(session, dict):
            raise PolicyViolation(f"Stored Session {session_id} must be an object")
        expected = {
            "schema_version": "1.0",
            "project_id": project_id,
            "session_id": session_id,
            "agent_id": actor["agent_id"],
            "account_id": actor["account_id"],
            "github_identity_type": actor["authenticated_identity_type"],
            "github_identity_id": actor["authenticated_identity_id"],
        }
        if any(session.get(key) != value for key, value in expected.items()):
            raise PolicyViolation(
                f"Session {session_id} is not owned by the authenticated Agent in this project"
            )
        try:
            _parse_datetime(session.get("created_at"))
        except (TypeError, ValueError) as exc:
            raise PolicyViolation(
                f"Stored Session {session_id} has no valid ISO 8601 created_at"
            ) from exc
        return session

    def get_issue(self, issue_ref: str, *, allow_closed: bool = True) -> dict[str, Any]:
        repository, issue_number, _ = self._resolve_issue_ref(issue_ref)
        response = self.client.get_json(
            f"/repos/{_quote_repo(repository)}/issues/{issue_number}"
        )
        if not isinstance(response, dict):
            raise PolicyViolation(f"GitHub returned an invalid Issue payload for {issue_ref}")
        if "pull_request" in response:
            raise PolicyViolation(f"{issue_ref} is a Pull Request, not a Business Issue")
        if not allow_closed and response.get("state") != "open":
            raise PolicyViolation(f"{issue_ref} is not open")
        return response

    def list_issue_comments(self, issue_ref: str) -> list[dict[str, Any]]:
        repository, issue_number, _ = self._resolve_issue_ref(issue_ref)
        path = f"/repos/{_quote_repo(repository)}/issues/{issue_number}/comments"
        comments: list[dict[str, Any]] = []
        for page in range(1, _MAX_COMMENT_PAGES + 1):
            response = self.client.get_json(path, params={"per_page": 100, "page": page})
            if not isinstance(response, list):
                raise PolicyViolation(f"GitHub returned invalid comments for {issue_ref}")
            comments.extend(item for item in response if isinstance(item, dict))
            if len(response) < 100:
                return comments
        raise PolicyViolation(
            f"Issue {issue_ref} has too many comments to scan safely "
            f"(more than {_MAX_COMMENT_PAGES * 100})"
        )

    def read_events(self) -> list[dict[str, Any]]:
        try:
            remote_file = self.client.get_contents(
                self.project_repository, _EVENT_PATH, ref=self.project_branch
            )
        except NotFoundError:
            return []
        return _parse_jsonl(remote_file.content)

    def publish_assignment(
        self,
        packet: dict[str, Any],
        *,
        actor_credential: str,
        actor_id: str | None = None,
    ) -> dict[str, Any]:
        _validate_assignment_packet(packet)
        config = self.load_project_config()
        actor, registry = self._authenticate_actor(actor_credential, actor_id)
        leader_id = config["leader"]["agent_id"]
        if actor["agent_id"] != leader_id:
            raise PolicyViolation("Only the configured Active Leader may publish Assignment Packets")
        if packet.get("created_by_leader") != actor["agent_id"]:
            raise PolicyViolation(
                "Assignment Packet created_by_leader must match the authenticated Active Leader"
            )
        worker_id = packet.get("preferred_worker_agent_id")
        if not isinstance(worker_id, str) or not worker_id:
            raise PolicyViolation(
                "Authenticated Assignment Packets must name preferred_worker_agent_id"
            )
        self._registered_agent(registry, worker_id)
        if worker_id == leader_id and config["leader"]["mode"] == "manager_only":
            raise PolicyViolation(
                "Leader cannot receive Worker assignments unless Leader-as-Worker mode is authorized"
            )
        if packet["project_id"] != config["project_id"]:
            raise PolicyViolation("Assignment Packet project_id does not match Project MADK configuration")

        issue_ref = packet["issue_ref"]
        issue = self.get_issue(issue_ref, allow_closed=False)
        if issue.get("state") != "open":
            raise PolicyViolation(f"Cannot publish new work to closed Issue {issue_ref}")

        assignment_id = packet["assignment_id"]
        event = OwnershipEvent.create(
            event_type="assignment.created",
            project_id=config["project_id"],
            aggregate_type="assignment",
            aggregate_id=assignment_id,
            actor_id=actor_id,
            idempotency_key=f"assignment:{assignment_id}:published",
            payload={
                "issue_ref": issue_ref,
                "assignment_type": packet["assignment_type"],
                "branch": packet["branch"],
                "points": packet["points"],
                "preferred_worker_agent_id": packet.get("preferred_worker_agent_id"),
            },
        )
        revision = self._append_event(event.to_dict())
        assignment_path = f".madk/assignments/{assignment_id}.json"
        self._write_immutable_json(
            assignment_path, packet, f"Record MADK assignment {assignment_id}"
        )

        marker = f"<!-- madk:assignment:{assignment_id} -->"
        comment_body = _render_marked_document(marker, "MADK Assignment Packet", packet)
        comment_id, created = self._ensure_issue_comment(issue_ref, marker, comment_body)
        return {
            "assignment_id": assignment_id,
            "issue_ref": issue_ref,
            "event_revision": revision,
            "assignment_path": assignment_path,
            "comment_id": comment_id,
            "comment_created": created,
        }

    def get_assignment_packet(
        self, issue_ref: str, assignment_id: str
    ) -> dict[str, Any]:
        _validate_id(assignment_id, "assignment_id")
        marker = f"<!-- madk:assignment:{assignment_id} -->"
        for comment in self.list_issue_comments(issue_ref):
            body = comment.get("body")
            if isinstance(body, str) and marker in body:
                packet = _extract_json_document(body, issue_ref)
                if packet.get("assignment_id") != assignment_id:
                    raise PolicyViolation("Assignment comment marker and payload ID do not match")
                if packet.get("issue_ref") != issue_ref:
                    raise PolicyViolation("Assignment Packet Issue reference does not match its comment")
                return packet
        raise NotFoundError(
            f"Assignment Packet {assignment_id} was not found in {issue_ref} comments"
        )

    def publish_handoff(
        self,
        report: dict[str, Any],
        *,
        actor_credential: str,
        actor_id: str | None = None,
    ) -> dict[str, Any]:
        _validate_handoff_report(report)
        config = self.load_project_config()
        actor, registry = self._authenticate_actor(actor_credential, actor_id)
        if report["project_id"] != config["project_id"]:
            raise PolicyViolation("Handoff Report project_id does not match Project MADK configuration")

        issue_ref = report["issue_ref"]
        self.get_issue(issue_ref, allow_closed=True)

        assignment_path = f".madk/assignments/{report['assignment_id']}.json"
        try:
            assignment_file = self.client.get_contents(
                self.project_repository, assignment_path, ref=self.project_branch
            )
        except NotFoundError as exc:
            raise PolicyViolation(
                f"Cannot publish handoff for unknown Assignment {report['assignment_id']}"
            ) from exc
        try:
            assignment_packet = json.loads(assignment_file.content)
        except json.JSONDecodeError as exc:
            raise PolicyViolation(
                f"Stored Assignment Packet {report['assignment_id']} is invalid JSON"
            ) from exc
        if not isinstance(assignment_packet, dict):
            raise PolicyViolation(
                f"Stored Assignment Packet {report['assignment_id']} must be an object"
            )
        _validate_assignment_packet(assignment_packet)
        if assignment_packet["project_id"] != config["project_id"]:
            raise PolicyViolation("Stored Assignment Packet belongs to another project")
        if assignment_packet["issue_ref"] != issue_ref:
            raise PolicyViolation("Handoff Issue reference does not match its Assignment Packet")
        if assignment_packet["branch"] != report["branch"]:
            raise PolicyViolation("Handoff branch does not match its Assignment Packet")
        if assignment_packet.get("created_by_leader") != config["leader"]["agent_id"]:
            raise PolicyViolation(
                "Stored Assignment Packet was not created by the configured Active Leader"
            )
        assigned_worker_id = assignment_packet.get("preferred_worker_agent_id")
        if not isinstance(assigned_worker_id, str) or not assigned_worker_id:
            raise PolicyViolation("Stored Assignment Packet has no authorized Worker identity")
        self._registered_agent(registry, assigned_worker_id)
        if actor["agent_id"] != assigned_worker_id:
            raise PolicyViolation(
                "Authenticated Agent is not the Worker assigned to this Assignment"
            )
        if actor["agent_id"] == config["leader"]["agent_id"] and config["leader"]["mode"] == "manager_only":
            raise PolicyViolation(
                "Leader cannot submit Worker Handoffs unless Leader-as-Worker mode is authorized"
            )
        self._load_session_for_actor(
            report["from_session_id"],
            project_id=config["project_id"],
            actor=actor,
        )

        repository, _, _ = self._resolve_issue_ref(issue_ref)
        checkpoint_sha = report["checkpoint_commit"]
        commit = self.client.get_json(
            f"/repos/{_quote_repo(repository)}/commits/{quote(checkpoint_sha, safe='')}"
        )
        if not isinstance(commit, dict) or not isinstance(commit.get("sha"), str):
            raise PolicyViolation(
                f"Checkpoint commit {checkpoint_sha} could not be verified in {repository}"
            )
        if not commit["sha"].lower().startswith(checkpoint_sha.lower()):
            raise PolicyViolation(
                f"GitHub returned a different commit for checkpoint {checkpoint_sha}"
            )
        branch_head_sha, branch_compare_status = self._verify_checkpoint_branch_ancestry(
            repository,
            report["branch"],
            commit["sha"],
        )

        handoff_id = report["handoff_id"]
        event = OwnershipEvent.create(
            event_type="assignment.handed_off",
            project_id=config["project_id"],
            aggregate_type="assignment",
            aggregate_id=report["assignment_id"],
            actor_id=actor_id,
            idempotency_key=f"handoff:{handoff_id}:recorded",
            payload={
                "handoff_id": handoff_id,
                "issue_ref": issue_ref,
                "checkpoint_commit": checkpoint_sha,
                "branch": report["branch"],
                "from_session_id": report["from_session_id"],
            },
        )
        revision = self._append_event(event.to_dict())
        handoff_path = f".madk/handoffs/{handoff_id}.json"
        self._write_immutable_json(
            handoff_path, report, f"Record MADK handoff {handoff_id}"
        )

        marker = f"<!-- madk:handoff:{handoff_id} -->"
        comment_body = _render_marked_document(marker, "MADK Handoff Report", report)
        comment_id, created = self._ensure_issue_comment(issue_ref, marker, comment_body)
        return {
            "handoff_id": handoff_id,
            "issue_ref": issue_ref,
            "event_revision": revision,
            "handoff_path": handoff_path,
            "comment_id": comment_id,
            "comment_created": created,
            "checkpoint_verified": True,
            "checkpoint_branch_verified": True,
            "branch_head_commit": branch_head_sha,
            "branch_compare_status": branch_compare_status,
        }

    def _verify_checkpoint_branch_ancestry(
        self,
        repository: str,
        branch_name: str,
        checkpoint_sha: str,
    ) -> tuple[str, str]:
        """Require the checkpoint commit to be equal to or an ancestor of the branch head."""
        branch_path = (
            f"/repos/{_quote_repo(repository)}/branches/"
            f"{quote(branch_name, safe='')}"
        )
        try:
            branch = self.client.get_json(branch_path)
        except NotFoundError as exc:
            raise PolicyViolation(
                f"Assigned branch {branch_name} was not found or is not accessible in {repository}"
            ) from exc

        if not isinstance(branch, dict) or branch.get("name") != branch_name:
            raise PolicyViolation(
                f"GitHub returned an invalid response for assigned branch {branch_name}"
            )
        branch_commit = branch.get("commit")
        branch_head_sha = (
            branch_commit.get("sha") if isinstance(branch_commit, dict) else None
        )
        if not isinstance(branch_head_sha, str) or not re.fullmatch(
            r"(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})", branch_head_sha
        ):
            raise PolicyViolation(
                f"GitHub returned an invalid head commit for assigned branch {branch_name}"
            )

        comparison_path = (
            f"/repos/{_quote_repo(repository)}/compare/"
            f"{quote(branch_head_sha, safe='')}...{quote(checkpoint_sha, safe='')}"
        )
        comparison = self.client.get_json(comparison_path)
        if not isinstance(comparison, dict):
            raise PolicyViolation(
                f"GitHub returned an invalid comparison for assigned branch {branch_name}"
            )
        if comparison.get("too_large") is True:
            raise PolicyViolation(
                f"GitHub comparison for assigned branch {branch_name} is too large to verify safely"
            )

        status = comparison.get("status")
        if status not in {"identical", "behind"}:
            if status in {"ahead", "diverged"}:
                raise PolicyViolation(
                    f"Checkpoint commit {checkpoint_sha} is not reachable from assigned "
                    f"branch {branch_name} (compare status: {status})"
                )
            raise PolicyViolation(
                f"GitHub returned an unknown comparison status for assigned branch "
                f"{branch_name}: {status!r}"
            )
        return branch_head_sha, status

    def get_handoff_report(self, handoff_id: str) -> dict[str, Any]:
        _validate_id(handoff_id, "handoff_id")
        path = f".madk/handoffs/{handoff_id}.json"
        remote_file = self.client.get_contents(
            self.project_repository, path, ref=self.project_branch
        )
        try:
            value = json.loads(remote_file.content)
        except json.JSONDecodeError as exc:
            raise PolicyViolation(f"Stored Handoff Report {handoff_id} is invalid JSON") from exc
        if not isinstance(value, dict):
            raise PolicyViolation(f"Stored Handoff Report {handoff_id} must be an object")
        if value.get("handoff_id") != handoff_id:
            raise PolicyViolation("Stored Handoff Report ID does not match its file path")
        return value

    def _resolve_issue_ref(self, issue_ref: str) -> tuple[str, int, dict[str, Any]]:
        validate_issue_ref(issue_ref)
        repository, raw_number = issue_ref.rsplit("#", 1)
        config = self.load_project_config()
        allowed = {item["full_name"].casefold() for item in config["repositories"]}
        if repository.casefold() not in allowed:
            raise PolicyViolation(
                f"Business Repository {repository} is not allowed by Project MADK configuration"
            )
        return repository, int(raw_number), config

    def _append_event(self, event: dict[str, Any]) -> int:
        required = {
            "schema_version",
            "event_id",
            "event_type",
            "project_id",
            "aggregate_type",
            "aggregate_id",
            "actor_id",
            "occurred_at",
            "recorded_at",
            "idempotency_key",
            "payload",
        }
        missing = required - event.keys()
        if missing:
            raise ValueError(f"Ownership Event is missing: {', '.join(sorted(missing))}")

        for attempt in range(self.max_conflict_retries):
            try:
                current_file = self.client.get_contents(
                    self.project_repository, _EVENT_PATH, ref=self.project_branch
                )
                current_content = current_file.content
                current_sha: str | None = current_file.sha
            except NotFoundError:
                current_content = ""
                current_sha = None

            existing = _parse_jsonl(current_content)
            for current in existing:
                if current.get("idempotency_key") == event["idempotency_key"]:
                    semantic_fields = (
                        "event_type",
                        "project_id",
                        "aggregate_type",
                        "aggregate_id",
                        "actor_id",
                        "payload",
                    )
                    if any(current.get(key) != event.get(key) for key in semantic_fields):
                        raise ConflictError(
                            f"Idempotency key {event['idempotency_key']} was reused for different event data"
                        )
                    return len(existing)
                if current.get("event_id") == event["event_id"]:
                    raise ConflictError(
                        f"Ownership Event ID {event['event_id']} already exists with another idempotency key"
                    )

            event_to_append = dict(event)
            event_to_append["expected_revision"] = len(existing)
            updated_content = current_content
            if updated_content and not updated_content.endswith("\n"):
                updated_content += "\n"
            updated_content += json.dumps(
                event_to_append, ensure_ascii=False, sort_keys=True
            ) + "\n"
            if len(updated_content.encode("utf-8")) > _MAX_EVENT_LOG_BYTES:
                raise PolicyViolation(
                    "Project event log is approaching the GitHub Contents API size limit; "
                    "event-log partitioning must be implemented before appending more events"
                )
            try:
                self.client.put_contents(
                    self.project_repository,
                    _EVENT_PATH,
                    updated_content,
                    message=f"Record MADK event {event['event_id']}",
                    sha=current_sha,
                    branch=self.project_branch,
                )
                return len(existing) + 1
            except GitHubConflictError:
                if attempt + 1 == self.max_conflict_retries:
                    raise ConflictError(
                        f"Could not append event after {self.max_conflict_retries} GitHub SHA conflicts"
                    )
                continue
        raise ConflictError("Could not append Ownership Event")

    def _write_immutable_json(
        self, path: str, document: dict[str, Any], message: str
    ) -> None:
        content = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        for attempt in range(self.max_conflict_retries):
            try:
                current = self.client.get_contents(
                    self.project_repository, path, ref=self.project_branch
                )
            except NotFoundError:
                current = None
            if current is not None:
                if current.content == content:
                    return
                raise ConflictError(
                    f"Immutable MADK artifact already exists with different content: {path}"
                )
            try:
                self.client.put_contents(
                    self.project_repository,
                    path,
                    content,
                    message=message,
                    branch=self.project_branch,
                )
                return
            except GitHubConflictError:
                if attempt + 1 == self.max_conflict_retries:
                    raise ConflictError(
                        f"Could not create immutable MADK artifact after "
                        f"{self.max_conflict_retries} SHA conflicts: {path}"
                    )
        raise ConflictError(f"Could not create immutable MADK artifact: {path}")

    def _ensure_issue_comment(
        self, issue_ref: str, marker: str, body: str
    ) -> tuple[int, bool]:
        for comment in self.list_issue_comments(issue_ref):
            existing_body = comment.get("body")
            if isinstance(existing_body, str) and marker in existing_body:
                if existing_body != body:
                    raise ConflictError(
                        f"Existing MADK comment marker has different content: {marker}"
                    )
                comment_id = comment.get("id")
                if isinstance(comment_id, int):
                    return comment_id, False
                raise PolicyViolation(
                    f"GitHub returned a MADK comment without a valid ID for {issue_ref}"
                )
        repository, issue_number, _ = self._resolve_issue_ref(issue_ref)
        response = self.client.post_json(
            f"/repos/{_quote_repo(repository)}/issues/{issue_number}/comments",
            {"body": body},
        )
        if not isinstance(response, dict) or not isinstance(response.get("id"), int):
            raise PolicyViolation(f"GitHub did not return a comment ID for {issue_ref}")
        return response["id"], True


def _parse_document(content: str, path: str) -> dict[str, Any]:
    if path.lower().endswith(".json"):
        try:
            value = json.loads(content)
        except json.JSONDecodeError as exc:
            raise PolicyViolation(f"Invalid JSON project configuration at {path}") from exc
    else:
        try:
            import yaml  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "Reading Project MADK YAML requires PyYAML (install madk-core[yaml])"
            ) from exc
        try:
            value = yaml.safe_load(content)
        except yaml.YAMLError as exc:
            raise PolicyViolation(f"Invalid YAML project configuration at {path}") from exc
    if not isinstance(value, dict):
        raise PolicyViolation(f"Project configuration at {path} must be an object")
    return value


def _parse_jsonl(content: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for line_number, line in enumerate(content.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise PolicyViolation(f"Invalid project event JSONL at line {line_number}") from exc
        if not isinstance(value, dict):
            raise PolicyViolation(f"Project event at line {line_number} must be an object")
        events.append(value)
    return events


def _validate_assignment_packet(packet: dict[str, Any]) -> None:
    if not isinstance(packet, dict):
        raise PolicyViolation("Assignment Packet must be a JSON object")
    required = {
        "schema_version",
        "assignment_id",
        "project_id",
        "issue_ref",
        "assignment_type",
        "goal",
        "scope",
        "out_of_scope",
        "acceptance_criteria",
        "dependencies",
        "points",
        "branch",
        "tests",
        "delivery",
        "reserved_continuation_authorized",
    }
    missing = required - packet.keys()
    if missing:
        raise PolicyViolation(f"Assignment Packet is missing: {', '.join(sorted(missing))}")
    if packet["schema_version"] != "1.0":
        raise PolicyViolation("Assignment Packet schema_version must be '1.0'")
    for key in ("assignment_id", "project_id", "goal", "branch"):
        if not isinstance(packet[key], str) or not packet[key].strip():
            raise PolicyViolation(f"Assignment Packet {key} must be a non-empty string")
    _validate_id(packet["assignment_id"], "assignment_id")
    validate_issue_ref(packet["issue_ref"])
    if packet["assignment_type"] not in {"active", "reserved", "rework"}:
        raise PolicyViolation("Assignment Packet assignment_type must be active, reserved, or rework")
    if isinstance(packet["points"], bool) or not isinstance(packet["points"], int) or packet["points"] not in _POINTS:
        raise PolicyViolation(f"Assignment Packet points must be one of {sorted(_POINTS)}")
    for key in ("scope", "out_of_scope", "acceptance_criteria", "dependencies", "tests", "delivery"):
        value = packet[key]
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            raise PolicyViolation(f"Assignment Packet {key} must be an array of strings")
    if not packet["acceptance_criteria"] or any(not item.strip() for item in packet["acceptance_criteria"]):
        raise PolicyViolation("Assignment Packet must include non-empty acceptance criteria")
    if not isinstance(packet["reserved_continuation_authorized"], bool):
        raise PolicyViolation("reserved_continuation_authorized must be a boolean")
    for key in ("preferred_worker_agent_id", "created_by_leader"):
        value = packet.get(key)
        if value is not None:
            if not isinstance(value, str) or not value.strip():
                raise PolicyViolation(f"Assignment Packet {key} must be a non-empty string when supplied")
            _validate_id(value, key)


def _validate_handoff_report(report: dict[str, Any]) -> None:
    if not isinstance(report, dict):
        raise PolicyViolation("Handoff Report must be a JSON object")
    required = {
        "schema_version",
        "handoff_id",
        "assignment_id",
        "project_id",
        "issue_ref",
        "from_session_id",
        "branch",
        "checkpoint_commit",
        "checkpoint_pushed",
        "completed",
        "remaining",
        "changed_files",
        "tests_run",
        "blockers",
        "created_at",
    }
    missing = required - report.keys()
    if missing:
        raise PolicyViolation(f"Handoff Report is missing: {', '.join(sorted(missing))}")
    if report["schema_version"] != "1.0":
        raise PolicyViolation("Handoff Report schema_version must be '1.0'")
    for key in ("handoff_id", "assignment_id", "project_id", "from_session_id", "branch"):
        if not isinstance(report[key], str) or not report[key].strip():
            raise PolicyViolation(f"Handoff Report {key} must be a non-empty string")
    _validate_id(report["handoff_id"], "handoff_id")
    _validate_id(report["assignment_id"], "assignment_id")
    validate_issue_ref(report["issue_ref"])
    if report["checkpoint_pushed"] is not True:
        raise PolicyViolation("Handoff requires checkpoint_pushed=true")
    if not isinstance(report["checkpoint_commit"], str) or not _COMMIT_PATTERN.fullmatch(report["checkpoint_commit"]):
        raise PolicyViolation("checkpoint_commit must be a hexadecimal Git commit SHA")
    for key in ("completed", "remaining", "changed_files", "blockers"):
        value = report[key]
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            raise PolicyViolation(f"Handoff Report {key} must be an array of strings")
    if not report["completed"] and not report["remaining"]:
        raise PolicyViolation("Handoff Report must describe completed or remaining work")
    if not isinstance(report["tests_run"], list):
        raise PolicyViolation("Handoff Report tests_run must be an array")
    for index, test in enumerate(report["tests_run"]):
        if not isinstance(test, dict) or not isinstance(test.get("command"), str) or not isinstance(test.get("result"), str):
            raise PolicyViolation(f"Handoff Report tests_run[{index}] requires command and result strings")
        if set(test) - {"command", "result", "notes"}:
            raise PolicyViolation(f"Handoff Report tests_run[{index}] contains unsupported fields")
        if "notes" in test and not isinstance(test["notes"], str):
            raise PolicyViolation(f"Handoff Report tests_run[{index}].notes must be a string")
    try:
        _parse_datetime(report["created_at"])
    except (TypeError, ValueError) as exc:
        raise PolicyViolation("Handoff Report created_at must be an ISO 8601 timestamp") from exc
    quota_id = report.get("quota_observation_id")
    if quota_id is not None and (not isinstance(quota_id, str) or not quota_id.strip()):
        raise PolicyViolation("quota_observation_id must be a non-empty string or null")


def _parse_datetime(value: str) -> datetime:
    if not isinstance(value, str):
        raise TypeError("timestamp must be a string")
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        raise ValueError("timestamp must include timezone")
    return parsed


def _validate_id(value: str, field: str) -> None:
    if not isinstance(value, str) or not _ID_PATTERN.fullmatch(value) or value in {".", ".."}:
        raise PolicyViolation(
            f"{field} must be a safe identifier using letters, numbers, dot, underscore, or hyphen"
        )


def _require_actor(actor_id: str) -> None:
    if not isinstance(actor_id, str) or not actor_id.strip():
        raise PolicyViolation("actor_id must identify the Leader or Worker")


def _validate_repository_name(repository: str) -> str:
    if not isinstance(repository, str):
        raise ValueError("Project MADK Repository must use owner/name format")
    parts = repository.split("/")
    if len(parts) != 2 or any(not part.strip() or part != part.strip() for part in parts):
        raise ValueError("Project MADK Repository must use owner/name format")
    return repository


def _quote_repo(repository: str) -> str:
    owner, name = _validate_repository_name(repository).split("/")
    return f"{quote(owner, safe='')}/{quote(name, safe='')}"


def _render_marked_document(marker: str, title: str, document: dict[str, Any]) -> str:
    payload = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True)
    return f"{marker}\n## {title}\n\n~~~json\n{payload}\n~~~\n"


def _extract_json_document(body: str, referent: str) -> dict[str, Any]:
    match = _JSON_FENCE.search(body)
    if not match:
        raise PolicyViolation(f"MADK comment for {referent} has no JSON payload")
    try:
        payload = json.loads(match.group(1))
    except json.JSONDecodeError as exc:
        raise PolicyViolation(f"MADK comment for {referent} contains invalid JSON") from exc
    if not isinstance(payload, dict):
        raise PolicyViolation(f"MADK comment for {referent} must contain a JSON object")
    return payload
