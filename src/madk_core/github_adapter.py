"""GitHub-backed Project MADK adapter for Issues, events, and handoff artifacts."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from io import StringIO
from typing import Any
from urllib.parse import quote, unquote, urlsplit

from . import decisions, delivery
from .config import validate_project_config
from .errors import AssignmentPacketMissing, ConflictError, NotFoundError, PolicyViolation
from .event_store import load_event_json, read_event_lines
from .github_client import GitHubApiError, GitHubClient, GitHubConflictError
from .identity import resolve_authenticated_agent, validate_agents_registry
from .issue_ref import validate_issue_ref
from .models import OwnershipEvent, acceptance_checklist, validate_checklist, validate_handoff_notes
from .token_broker.server import installation_for

_LEGACY_EVENT_PATH = ".madk/events/events.jsonl"
_EVENT_MANIFEST_PATH = ".madk/events/manifest.json"
_EVENT_PARTITIONS_DIR = ".madk/events/partitions"
_EVENT_SNAPSHOTS_DIR = ".madk/events/snapshots"
_EVENT_STORAGE_VERSION = "2.0"
_DEFAULT_EVENT_PARTITION_BYTES = 256_000
_MAX_EVENT_MANIFEST_BYTES = 900_000
_MAX_CONTENTS_RETRIES = 5
_MAX_COMMENT_PAGES = 100
_POINTS = {1, 2, 3, 5, 8, 13}
_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")
_COMMIT_PATTERN = re.compile(r"^[0-9a-fA-F]{7,64}$")
_JSON_FENCE = re.compile(r"~~~json\s*(.*?)\s*~~~", re.DOTALL)
_MADK_MARKER_RE = re.compile(
    r"<!-- madk:(assignment|handoff):([A-Za-z0-9][A-Za-z0-9_.-]{0,99}) -->"
)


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
        broker_verified_installation_id: int | None = None,
        max_conflict_retries: int = _MAX_CONTENTS_RETRIES,
        event_partition_size_bytes: int = _DEFAULT_EVENT_PARTITION_BYTES,
    ) -> None:
        self.client = client
        self.project_repository = _validate_repository_name(project_repository)
        self.project_branch = project_branch
        self.config_path = config_path
        self.agents_path = agents_path
        if broker_verified_installation_id is not None:
            raise ValueError("Installation identity requires a broker client")
        if max_conflict_retries < 1:
            raise ValueError("max_conflict_retries must be at least one")
        if not 512 <= event_partition_size_bytes <= 512_000:
            raise ValueError("event_partition_size_bytes must be between 512 and 512000")
        self.max_conflict_retries = max_conflict_retries
        self.event_partition_size_bytes = event_partition_size_bytes

    def require_private_project(self) -> None:
        """Check the actual destination before writing administrative state."""
        metadata = self.client.get_json(f"/repos/{_quote_repo(self.project_repository)}")
        if (
            not isinstance(metadata, dict)
            or metadata.get("private") is not True
            or metadata.get("visibility") != "private"
            or str(metadata.get("full_name")).casefold() != self.project_repository.casefold()
        ):
            raise PolicyViolation("Expected the named private Project MADK repository")

    def check_identity(self, credential: str, expected_agent: str | None = None) -> dict[str, Any]:
        """Return non-secret fields only. Read access does not imply write access."""
        self.require_private_project()
        actor, _ = self._authenticate_actor(credential, expected_agent)
        config = self.load_project_config()
        return {
            "project_id": config["project_id"],
            "agent_id": actor["agent_id"],
            "github_user_id": actor["authenticated_github_user_id"],
            "is_leader": config["leader"]["agent_id"] == actor["agent_id"],
        }

    def _read_ref(self):
        if not self.project_branch and hasattr(self.client, "project_revision"):
            return self.client.project_revision(self.project_repository)
        return self.project_branch

    def load_project_config(self) -> dict[str, Any]:
        ref = self._read_ref()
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
                    self.project_repository, path, ref=ref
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
        ref = self._read_ref()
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
                    self.project_repository, path, ref=ref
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
        installation = installation_for(self.client, self.project_repository)
        github_user_unavailable = False
        try:
            github_user = self.client.get_json("/user")
        except NotFoundError:
            github_user_unavailable = True
            github_user = None
        except GitHubApiError as exc:
            if exc.status_code not in {403, 404}:
                raise
            github_user_unavailable = True
            github_user = None

        if not github_user_unavailable:
            if not isinstance(github_user, dict):
                raise PolicyViolation("GitHub returned an invalid authenticated user payload")
            if installation is not None:
                raise PolicyViolation(
                    "The token authenticated as a GitHub user, but broker-verified "
                    "installation context was supplied; refusing the identity mismatch"
                )
            github_identity = {
                "type": "user",
                "id": github_user.get("id"),
                "login": github_user.get("login"),
            }
        else:
            if installation is None:
                raise PolicyViolation(
                    "GitHub token did not authenticate as a user and no broker-verified "
                    "App installation ID was supplied. The manual CLI supports "
                    "user-bound tokens only; installation tokens require the trusted "
                    "token-broker integration."
                )
            github_identity = {
                "type": "installation",
                "id": installation,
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

    def get_parent_issue(self, issue_ref: str) -> dict[str, Any] | None:
        """Return the native parent Issue, or None when GitHub returns 404.

        A 404 from GitHub's parent endpoint cannot distinguish an Issue with no
        parent from a parent that is not visible to the current token.
        """
        self.get_issue(issue_ref, allow_closed=True)
        repository, issue_number, config = self._resolve_issue_ref(issue_ref)
        path = f"/repos/{_quote_repo(repository)}/issues/{issue_number}/parent"
        try:
            response = self.client.get_json(path)
        except NotFoundError:
            return None
        if not isinstance(response, dict) or "pull_request" in response:
            raise PolicyViolation(f"GitHub returned an invalid parent Issue for {issue_ref}")
        parent_ref = _issue_ref_from_payload(response, referent=f"parent of {issue_ref}")
        allowed = {item["full_name"].casefold() for item in config["repositories"]}
        parent_repository = parent_ref.rsplit("#", 1)[0]
        if parent_repository.casefold() not in allowed:
            raise PolicyViolation(
                f"Parent Issue {parent_ref} belongs to a Business Repository outside the Project MADK allowlist"
            )
        result = dict(response)
        result["issue_ref"] = parent_ref
        return result

    def list_sub_issues(self, issue_ref: str) -> list[dict[str, Any]]:
        """List native child Issues using fully qualified refs."""
        self.get_issue(issue_ref, allow_closed=True)
        repository, issue_number, config = self._resolve_issue_ref(issue_ref)
        path = f"/repos/{_quote_repo(repository)}/issues/{issue_number}/sub_issues"
        response = self.client.get_json(path, params={"per_page": 100, "page": 1})
        if not isinstance(response, list) or len(response) > 100:
            raise PolicyViolation(f"GitHub returned an invalid sub-issue list for {issue_ref}")
        allowed = {item["full_name"].casefold() for item in config["repositories"]}
        children: list[dict[str, Any]] = []
        for index, child in enumerate(response):
            if not isinstance(child, dict) or "pull_request" in child:
                raise PolicyViolation(
                    f"GitHub returned an invalid sub-issue at index {index} for {issue_ref}"
                )
            child_ref = _issue_ref_from_payload(child, referent=f"sub-issue {index} of {issue_ref}")
            child_repository = child_ref.rsplit("#", 1)[0]
            if child_repository.casefold() not in allowed:
                raise PolicyViolation(
                    f"Sub-issue {child_ref} belongs to a Business Repository outside the Project MADK allowlist"
                )
            normalized = dict(child)
            normalized["issue_ref"] = child_ref
            children.append(normalized)
        return children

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

    def reconcile_issue_comments(self, issue_ref: str) -> dict[str, Any]:
        """Read-only reconciliation of MADK marker comments against event/artifact authority."""
        self.get_issue(issue_ref, allow_closed=True)
        events = self.read_events()
        event_groups: dict[str, list[dict[str, Any]]] = {}
        expected_markers: set[str] = set()

        for event in events:
            event_type = event.get("event_type")
            payload = event.get("payload")
            if not isinstance(payload, dict):
                continue
            if event_type == "assignment.created":
                identifier = event.get("aggregate_id")
                kind = "assignment"
            elif event_type == "assignment.handed_off":
                identifier = payload.get("handoff_id")
                kind = "handoff"
            else:
                continue
            if not isinstance(identifier, str) or not identifier:
                continue
            marker = f"<!-- madk:{kind}:{identifier} -->"
            event_groups.setdefault(marker, []).append(event)
            if payload.get("issue_ref") == issue_ref:
                expected_markers.add(marker)

        comments = self.list_issue_comments(issue_ref)
        comment_groups: dict[str, list[dict[str, Any]]] = {}
        for comment in comments:
            body = comment.get("body")
            if not isinstance(body, str):
                continue
            for match in _MADK_MARKER_RE.finditer(body):
                comment_groups.setdefault(match.group(0), []).append(comment)

        marker_reports: list[dict[str, Any]] = []
        for marker in sorted(expected_markers | set(comment_groups)):
            match = _MADK_MARKER_RE.fullmatch(marker)
            if match is None:
                continue
            kind, identifier = match.groups()
            path = (
                f".madk/assignments/{identifier}.json"
                if kind == "assignment"
                else f".madk/handoffs/{identifier}.json"
            )
            marker_events = event_groups.get(marker, [])
            correctly_scoped_events = [
                event for event in marker_events
                if isinstance(event.get("payload"), dict)
                and event["payload"].get("issue_ref") == issue_ref
            ]
            if not marker_events:
                event_status = "missing"
            elif len(marker_events) > 1:
                event_status = "duplicate"
            elif not correctly_scoped_events:
                event_status = "wrong_issue"
            else:
                event_status = "present"

            artifact: dict[str, Any] | None = None
            artifact_status = "present"
            artifact_error: str | None = None
            try:
                artifact_file = self.client.get_contents(
                    self.project_repository, path, ref=self.project_branch
                )
            except NotFoundError:
                artifact_status = "missing"
            else:
                try:
                    parsed_artifact = json.loads(artifact_file.content)
                    if not isinstance(parsed_artifact, dict):
                        raise PolicyViolation("Artifact must be a JSON object")
                    if kind == "assignment":
                        _validate_assignment_packet(parsed_artifact)
                        artifact_id = parsed_artifact.get("assignment_id")
                    else:
                        _validate_handoff_report(parsed_artifact)
                        artifact_id = parsed_artifact.get("handoff_id")
                    if artifact_id != identifier or parsed_artifact.get("issue_ref") != issue_ref:
                        raise PolicyViolation("Artifact identity or Issue reference does not match its marker")
                    artifact = parsed_artifact
                except (json.JSONDecodeError, PolicyViolation) as exc:
                    artifact_status = "invalid"
                    artifact_error = str(exc)

            group = comment_groups.get(marker, [])
            comment_payloads: list[tuple[int, dict[str, Any] | None, str | None]] = []
            for comment in group:
                comment_id = comment.get("id")
                if isinstance(comment_id, bool) or not isinstance(comment_id, int):
                    raise PolicyViolation(
                        f"GitHub returned a MADK marker comment without a valid ID for {issue_ref}"
                    )
                body = comment.get("body")
                try:
                    if not isinstance(body, str):
                        raise PolicyViolation("Comment body is not text")
                    payload = _extract_json_document(body, marker)
                    comment_payloads.append((comment_id, payload, None))
                except PolicyViolation as exc:
                    comment_payloads.append((comment_id, None, str(exc)))

            equivalent_ids: list[int] = []
            conflicting_ids: list[int] = []
            if artifact is not None:
                expected_json = _canonical_json(artifact)
                for comment_id, payload, error in comment_payloads:
                    if error is None and payload is not None and _canonical_json(payload) == expected_json:
                        equivalent_ids.append(comment_id)
                    else:
                        conflicting_ids.append(comment_id)
            else:
                valid_payloads = [
                    (comment_id, payload) for comment_id, payload, error in comment_payloads
                    if error is None and payload is not None
                ]
                if valid_payloads:
                    first_json = _canonical_json(valid_payloads[0][1])
                    for comment_id, payload, error in comment_payloads:
                        if error is None and payload is not None and _canonical_json(payload) == first_json:
                            equivalent_ids.append(comment_id)
                        else:
                            conflicting_ids.append(comment_id)
                else:
                    conflicting_ids.extend(item[0] for item in comment_payloads)

            equivalent_ids.sort()
            conflicting_ids.sort()
            duplicate_ids = equivalent_ids[1:] if len(equivalent_ids) > 1 else []
            if conflicting_ids or event_status in {"missing", "wrong_issue", "duplicate"}:
                status = "conflict"
            elif artifact_status == "invalid":
                status = "conflict"
            elif artifact_status == "missing":
                status = "incomplete"
            elif not group:
                status = "missing_comment"
            elif duplicate_ids:
                status = "duplicate"
            else:
                status = "clean"

            marker_reports.append({
                "marker": marker,
                "kind": kind,
                "id": identifier,
                "status": status,
                "event_status": event_status,
                "event_ids": [
                    event.get("event_id") for event in marker_events
                    if isinstance(event.get("event_id"), str)
                ],
                "artifact_path": path,
                "artifact_status": artifact_status,
                "artifact_error": artifact_error,
                "comment_ids": sorted(item[0] for item in comment_payloads),
                "canonical_comment_id": (
                    equivalent_ids[0]
                    if artifact is not None and event_status == "present" and equivalent_ids
                    else None
                ),
                "equivalent_comment_ids": equivalent_ids,
                "duplicate_comment_ids": duplicate_ids,
                "conflicting_comment_ids": conflicting_ids,
            })

        counts = {
            "clean": sum(item["status"] == "clean" for item in marker_reports),
            "duplicate": sum(bool(item["duplicate_comment_ids"]) for item in marker_reports),
            "conflict": sum(item["status"] == "conflict" for item in marker_reports),
            "incomplete": sum(item["status"] == "incomplete" for item in marker_reports),
            "missing_comment": sum(item["status"] == "missing_comment" for item in marker_reports),
        }
        if counts["conflict"]:
            status = "conflicts"
        elif counts["incomplete"] or counts["missing_comment"]:
            status = "incomplete"
        elif counts["duplicate"]:
            status = "duplicates"
        else:
            status = "clean"
        return {
            "issue_ref": issue_ref,
            "status": status,
            "read_only": True,
            "mutations_performed": 0,
            "marker_count": len(marker_reports),
            "counts": counts,
            "markers": marker_reports,
            "policy": (
                "Ownership Events record lifecycle transitions; immutable JSON artifacts are the canonical "
                "Assignment/Handoff payloads; Issue comments are repairable human-facing projections."
            ),
        }

    def read_events(self) -> list[dict[str, Any]]:
        ref = self._read_ref()
        if ref != self.project_branch:
            return GitHubProjectAdapter(
                self.client, self.project_repository, project_branch=ref
            ).read_events()
        try:
            manifest_file = self.client.get_contents(
                self.project_repository, _EVENT_MANIFEST_PATH, ref=self.project_branch
            )
        except NotFoundError:
            try:
                legacy_file = self.client.get_contents(
                    self.project_repository, _LEGACY_EVENT_PATH, ref=self.project_branch
                )
            except NotFoundError:
                return []
            return _parse_jsonl(legacy_file.content)
        _, _, _, events = self._read_event_state(manifest_file=manifest_file)
        return events

    def migrate_event_log(self) -> dict[str, Any]:
        """Idempotently migrate the legacy JSONL file into bounded v2 partitions."""
        self.require_private_project()
        project_id = self.load_project_config()["project_id"]
        for attempt in range(self.max_conflict_retries):
            try:
                manifest_file = self.client.get_contents(
                    self.project_repository, _EVENT_MANIFEST_PATH, ref=self.project_branch
                )
            except NotFoundError:
                manifest_file = None

            if manifest_file is not None:
                state = self._read_event_state(manifest_file=manifest_file)
                manifest = state[1]
                if manifest["project_id"] != project_id:
                    raise PolicyViolation("Event manifest project_id does not match Project MADK configuration")
                self._assert_legacy_source_unchanged(manifest)
                return {
                    "migrated": False,
                    "event_count": len(state[3]),
                    "partition_count": len(manifest["partitions"]),
                    "manifest_path": _EVENT_MANIFEST_PATH,
                }

            try:
                legacy_file = self.client.get_contents(
                    self.project_repository, _LEGACY_EVENT_PATH, ref=self.project_branch
                )
            except NotFoundError:
                legacy_file = None

            legacy_content = legacy_file.content if legacy_file is not None else ""
            legacy_events = _parse_jsonl(legacy_content)
            _validate_unique_event_history(legacy_events)
            for event in legacy_events:
                if event.get("project_id") != project_id:
                    raise PolicyViolation(
                        "Legacy Ownership Event project_id does not match Project MADK configuration"
                    )

            legacy_sha = legacy_file.sha if legacy_file is not None else None
            partitions = _build_legacy_event_partitions(
                legacy_events,
                project_id=project_id,
                legacy_sha=legacy_sha,
                max_bytes=self.event_partition_size_bytes,
            )
            for partition in partitions:
                try:
                    self._write_immutable_json(
                        _event_partition_path(partition["partition_id"]),
                        partition,
                        f"Migrate MADK event partition {partition['partition_id']}",
                    )
                except ConflictError:
                    # A concurrent migrator may already have published the manifest
                    # and started appending to the formerly empty active partition.
                    try:
                        concurrent_manifest_file = self.client.get_contents(
                            self.project_repository, _EVENT_MANIFEST_PATH, ref=self.project_branch
                        )
                    except NotFoundError:
                        raise
                    concurrent_manifest = _parse_event_manifest(concurrent_manifest_file.content)
                    if concurrent_manifest["project_id"] != project_id:
                        raise
                    concurrent_state = self._read_event_state(
                        manifest_file=concurrent_manifest_file
                    )
                    self._assert_legacy_source_unchanged(concurrent_manifest)
                    return {
                        "migrated": False,
                        "event_count": len(concurrent_state[3]),
                        "partition_count": len(concurrent_manifest["partitions"]),
                        "manifest_path": _EVENT_MANIFEST_PATH,
                    }

            # Do not publish a manifest from a stale legacy snapshot.
            if legacy_file is not None:
                try:
                    latest_legacy = self.client.get_contents(
                        self.project_repository, _LEGACY_EVENT_PATH, ref=self.project_branch
                    )
                except NotFoundError as exc:
                    raise ConflictError(
                        "Legacy event log disappeared during migration; retry after writers stop"
                    ) from exc
                if latest_legacy.sha != legacy_sha:
                    continue

            manifest = {
                "schema_version": _EVENT_STORAGE_VERSION,
                "storage_format": "partitioned-json",
                "project_id": project_id,
                "partition_size_limit_bytes": self.event_partition_size_bytes,
                "partitions": [item["partition_id"] for item in partitions],
                "active_partition_id": partitions[-1]["partition_id"],
                "next_partition_sequence": len(partitions) + 1,
                "legacy_source_sha": legacy_sha,
                "legacy_event_count": len(legacy_events),
            }
            manifest_content = _serialize_json_document(manifest)
            if len(manifest_content.encode("utf-8")) > _MAX_EVENT_MANIFEST_BYTES:
                raise PolicyViolation("Event manifest is too large; hierarchical manifest partitioning is required")

            try:
                self.client.put_contents(
                    self.project_repository,
                    _EVENT_MANIFEST_PATH,
                    manifest_content,
                    message="Initialize partitioned MADK Ownership Event log",
                    branch=self.project_branch,
                )
            except GitHubConflictError:
                try:
                    current_manifest = self.client.get_contents(
                        self.project_repository, _EVENT_MANIFEST_PATH, ref=self.project_branch
                    )
                except NotFoundError:
                    continue
                current = _parse_event_manifest(current_manifest.content)
                if current["project_id"] != project_id:
                    raise ConflictError("Another migration created an Event manifest for a different project")
                state = self._read_event_state(manifest_file=current_manifest)
                self._assert_legacy_source_unchanged(current)
                return {
                    "migrated": False,
                    "event_count": len(state[3]),
                    "partition_count": len(current["partitions"]),
                    "manifest_path": _EVENT_MANIFEST_PATH,
                }

            self._assert_legacy_source_unchanged(manifest)
            migrated_state = self._read_event_state()
            return {
                "migrated": legacy_file is not None,
                "event_count": len(migrated_state[3]),
                "partition_count": len(partitions),
                "manifest_path": _EVENT_MANIFEST_PATH,
                "legacy_source_sha": legacy_sha,
            }

        raise ConflictError(
            f"Could not initialize partitioned event storage after {self.max_conflict_retries} retries"
        )

    def write_event_snapshot(self, state: dict[str, Any]) -> dict[str, Any]:
        """Persist an immutable rebuildable projection; never delete or rewrite events."""
        if not isinstance(state, dict):
            raise PolicyViolation("Event snapshot state must be a JSON object")
        self.migrate_event_log()
        manifest_file, manifest, _, events = self._read_event_state()
        self._assert_legacy_source_unchanged(manifest)
        revision = len(events)
        state_digest = hashlib.sha256(
            json.dumps(state, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        snapshot_id = f"rev-{revision:012d}-{state_digest[:12]}"
        snapshot = {
            "schema_version": "1.0",
            "snapshot_id": snapshot_id,
            "project_id": manifest["project_id"],
            "source_storage_version": _EVENT_STORAGE_VERSION,
            "through_revision": revision,
            "event_count": revision,
            "last_event_id": events[-1]["event_id"] if events else None,
            "state": state,
        }
        path = f"{_EVENT_SNAPSHOTS_DIR}/{snapshot_id}.json"
        content = _serialize_json_document(snapshot)
        if len(content.encode("utf-8")) > _MAX_EVENT_MANIFEST_BYTES:
            raise PolicyViolation("Event snapshot exceeds the safe GitHub Contents API size limit")
        self._write_immutable_json(path, snapshot, f"Create MADK event snapshot {snapshot_id}")
        return {
            "snapshot_id": snapshot_id,
            "snapshot_path": path,
            "through_revision": revision,
            "event_count": revision,
        }

    def _read_event_state(
        self, *, manifest_file: Any | None = None
    ) -> tuple[Any, dict[str, Any], list[tuple[dict[str, Any], Any]], list[dict[str, Any]]]:
        if manifest_file is None:
            manifest_file = self.client.get_contents(
                self.project_repository, _EVENT_MANIFEST_PATH, ref=self.project_branch
            )
        manifest = _parse_event_manifest(manifest_file.content)
        partitions: list[tuple[dict[str, Any], Any]] = []
        events: list[dict[str, Any]] = []
        expected_first_revision = 1
        for index, partition_id in enumerate(manifest["partitions"]):
            path = _event_partition_path(partition_id)
            try:
                partition_file = self.client.get_contents(
                    self.project_repository, path, ref=self.project_branch
                )
            except NotFoundError as exc:
                raise PolicyViolation(f"Event manifest references missing partition {partition_id}") from exc
            partition = _parse_event_partition(partition_file.content)
            if partition["partition_id"] != partition_id:
                raise PolicyViolation(f"Event partition ID does not match its path: {partition_id}")
            if partition["project_id"] != manifest["project_id"]:
                raise PolicyViolation(f"Event partition {partition_id} belongs to another project")
            if partition["first_revision"] != expected_first_revision:
                raise PolicyViolation(f"Event partition {partition_id} has a non-contiguous revision range")
            if index < len(manifest["partitions"]) - 1 and partition["state"] != "sealed":
                raise PolicyViolation(f"Non-active event partition {partition_id} is not sealed")
            if len(partition_file.content.encode("utf-8")) > manifest["partition_size_limit_bytes"]:
                raise PolicyViolation(f"Event partition {partition_id} exceeds its declared size limit")
            for event in partition["events"]:
                if event.get("project_id") != manifest["project_id"]:
                    raise PolicyViolation(f"Event in partition {partition_id} belongs to another project")
            partitions.append((partition, partition_file))
            events.extend(partition["events"])
            expected_first_revision += len(partition["events"])
        _validate_unique_event_history(events)
        return manifest_file, manifest, partitions, events

    def _assert_legacy_source_unchanged(self, manifest: dict[str, Any]) -> None:
        expected_sha = manifest.get("legacy_source_sha")
        if expected_sha is None:
            return
        try:
            legacy_file = self.client.get_contents(
                self.project_repository, _LEGACY_EVENT_PATH, ref=self.project_branch
            )
        except NotFoundError as exc:
            raise ConflictError(
                "Migrated legacy event log is missing; retain it as a read-only migration backup"
            ) from exc
        if legacy_file.sha != expected_sha:
            raise ConflictError(
                "Legacy events.jsonl changed after v2 migration. Stop old adapters and reconcile "
                "the appended legacy events before writing through the partitioned adapter."
            )

    def _rollover_event_partition(
        self,
        manifest_file: Any,
        manifest: dict[str, Any],
        event_count: int,
    ) -> None:
        sequence = manifest["next_partition_sequence"]
        partition_id = f"segment-{sequence:08d}"
        path = _event_partition_path(partition_id)
        latest_manifest_file = self.client.get_contents(
            self.project_repository, _EVENT_MANIFEST_PATH, ref=self.project_branch
        )
        latest_manifest = _parse_event_manifest(latest_manifest_file.content)
        if partition_id in latest_manifest["partitions"]:
            return
        empty_partition = {
            "schema_version": _EVENT_STORAGE_VERSION,
            "partition_id": partition_id,
            "project_id": manifest["project_id"],
            "first_revision": event_count + 1,
            "state": "open",
            "events": [],
        }
        try:
            partition_file = self.client.get_contents(
                self.project_repository, path, ref=self.project_branch
            )
        except NotFoundError:
            try:
                self.client.put_contents(
                    self.project_repository,
                    path,
                    _serialize_json_document(empty_partition),
                    message=f"Create MADK event partition {partition_id}",
                    branch=self.project_branch,
                )
            except GitHubConflictError:
                pass
            partition_file = self.client.get_contents(
                self.project_repository, path, ref=self.project_branch
            )

        existing_partition = _parse_event_partition(partition_file.content)
        if any(
            existing_partition.get(key) != empty_partition.get(key)
            for key in ("schema_version", "partition_id", "project_id", "first_revision", "state")
        ):
            raise ConflictError(f"Event partition path is occupied by incompatible data: {path}")
        if existing_partition["events"]:
            latest_manifest_file = self.client.get_contents(
                self.project_repository, _EVENT_MANIFEST_PATH, ref=self.project_branch
            )
            latest_manifest = _parse_event_manifest(latest_manifest_file.content)
            if partition_id in latest_manifest["partitions"]:
                return
            raise ConflictError(f"Unreferenced event partition {partition_id} is not empty")

        updated_manifest = dict(manifest)
        updated_manifest["partitions"] = [*manifest["partitions"], partition_id]
        updated_manifest["active_partition_id"] = partition_id
        updated_manifest["next_partition_sequence"] = sequence + 1
        updated_content = _serialize_json_document(updated_manifest)
        if len(updated_content.encode("utf-8")) > _MAX_EVENT_MANIFEST_BYTES:
            raise PolicyViolation("Event manifest is too large; hierarchical manifest partitioning is required")
        try:
            self.client.put_contents(
                self.project_repository,
                _EVENT_MANIFEST_PATH,
                updated_content,
                message=f"Advance MADK event log to partition {partition_id}",
                sha=manifest_file.sha,
                branch=self.project_branch,
            )
        except GitHubConflictError:
            latest_manifest_file = self.client.get_contents(
                self.project_repository, _EVENT_MANIFEST_PATH, ref=self.project_branch
            )
            latest_manifest = _parse_event_manifest(latest_manifest_file.content)
            if partition_id in latest_manifest["partitions"]:
                return
            raise

    def _check_read_first(self, repository, paths):
        if not paths:
            return
        base = f"/repos/{_quote_repo(repository)}"
        revision = None
        for path in paths:
            try:
                if revision is None:
                    revision = self.client.get_json(base + "/commits/HEAD")["sha"]
                    if not re.fullmatch("[0-9a-f]{40}", revision):
                        raise ValueError
                entry = self.client.get_json(
                    f"{base}/contents/{quote(path, safe='/')}", params={"ref": revision}
                )
                if (isinstance(entry, dict) and entry.get("type") == "file"
                        and entry.get("path") == path and not entry.get("submodule_git_url")):
                    continue
            except (GitHubApiError, NotFoundError, OSError, ValueError, KeyError, TypeError):
                pass
            raise PolicyViolation(
                f"Cannot verify read_first file {path!r} in {repository}. Check contents access, "
                "correct the path or commit the file on the default branch before publishing."
            )

    def publish_assignment(
        self,
        packet: dict[str, Any],
        *,
        actor_credential: str,
        actor_id: str | None = None,
        dispatch_check=None,
        before_write=None,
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
        worker = self._registered_agent(registry, worker_id)
        if worker_id == leader_id and config["leader"]["mode"] == "manager_only":
            raise PolicyViolation(
                "Leader cannot receive Worker assignments unless Leader-as-Worker mode is authorized"
            )
        if packet["project_id"] != config["project_id"]:
            raise PolicyViolation("Assignment Packet project_id does not match Project MADK configuration")

        target = self.delivery_repository(packet, config)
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
            actor_id=actor["agent_id"],
            idempotency_key=f"assignment:{assignment_id}:published",
            payload={
                "issue_ref": issue_ref,
                "assignment_type": packet["assignment_type"],
                **({"rework_of": packet["rework_of"]} if "rework_of" in packet else {}),
                **({"baseline": config["policies"]["outcome_control"]["baseline"]}
                   if "outcome_control" in config["policies"] else {}),
                **({"delivery_repository": packet["delivery_repository"]}
                   if "delivery_repository" in packet else {}),
                "branch": packet["branch"],
                "points": packet["points"],
                "preferred_worker_agent_id": packet.get("preferred_worker_agent_id"),
            },
        )
        # Reject unsupported dispatch even before legacy-log migration. The append
        # repeats the check against each CAS snapshot after resolving retries.
        history = self.read_events()
        assignment_path = f".madk/assignments/{assignment_id}.json"
        if not any(e["idempotency_key"] == event.idempotency_key for e in history):
            delivery.guard_transition(event.to_dict(), history)
            self._check_read_first(target, packet.get("read_first", []))
        else:
            try:
                stored = self.get_assignment_packet(issue_ref, assignment_id)
            except AssignmentPacketMissing:
                # A legacy event does not contain scope, tests or acceptance criteria.
                # Without an approved plan or the original packet we cannot bind a retry.
                if "dispatch" not in config["policies"]:
                    raise PolicyViolation(
                        "Missing legacy packet and policies.dispatch; reconcile the original plan"
                    ) from None
                self._check_read_first(target, packet.get("read_first", []))
            else:
                if stored != packet:
                    raise ConflictError("Immutable assignment changed during retry")
        plan = config["policies"].get("dispatch")

        def check_authority():
            if dispatch_check:
                dispatch_check(config)
            if self.load_project_config() != config:
                raise ConflictError("Project plan changed during dispatch")
            current_actor, current_registry = self._authenticate_actor(actor_credential, actor_id)
            current_worker = self._registered_agent(current_registry, worker_id)
            if current_actor != actor or current_worker != worker or current_registry != registry:
                raise ConflictError("Leader or Worker binding changed during dispatch")
            if before_write:
                before_write()

        def check(current):
            check_authority()
            if plan is None and any(
                e["idempotency_key"] == event.idempotency_key and "baseline" not in e["payload"]
                for e in current
            ):
                return  # Only repair an already committed legacy write.
            decisions.gate(config, packet, current, registry)

        check(history)
        revision = self._append_event(event.to_dict(), guard=check)
        check_authority()
        self._write_immutable_json(
            assignment_path, packet, f"Record MADK assignment {assignment_id}",
            before_write=before_write,
        )

        marker = f"<!-- madk:assignment:{assignment_id} -->"
        comment_body = _render_marked_document(marker, "MADK Assignment Packet", packet)
        comment_id, created, comment_report = self._ensure_issue_comment(
            issue_ref, marker, comment_body, before_post=check_authority
        )
        return {
            "assignment_id": assignment_id,
            "issue_ref": issue_ref,
            "event_revision": revision,
            "assignment_path": assignment_path,
            "acceptance_checklist": acceptance_checklist(packet),
            "comment_id": comment_id,
            "comment_created": created,
            "comment_status": comment_report["status"],
            "comment_duplicate_ids": comment_report["duplicate_comment_ids"],
        }

    def get_assignment_packet(
        self, issue_ref: str, assignment_id: str, *, expected_worker: str | None = None,
        expected_project: str | None = None,
    ) -> dict[str, Any]:
        _validate_id(assignment_id, "assignment_id")
        path = f".madk/assignments/{assignment_id}.json"
        try:
            remote_file = self.client.get_contents(
                self.project_repository, path, ref=self.project_branch
            )
        except NotFoundError as exc:
            raise AssignmentPacketMissing("Assignment packet unavailable") from exc
        try:
            packet = json.loads(remote_file.content)
        except json.JSONDecodeError as exc:
            raise PolicyViolation(f"Stored Assignment Packet {assignment_id} is invalid JSON") from exc
        if not isinstance(packet, dict):
            raise PolicyViolation(f"Stored Assignment Packet {assignment_id} must be a JSON object")
        _validate_assignment_packet(packet)
        if packet.get("assignment_id") != assignment_id or packet.get("issue_ref") != issue_ref:
            raise PolicyViolation("Stored Assignment Packet identity or Issue reference does not match the request")
        if (expected_worker is not None and packet.get("preferred_worker_agent_id") != expected_worker
                or expected_project is not None and packet["project_id"] != expected_project):
            raise PolicyViolation("Assignment does not belong to this Worker")
        event = self._require_ownership_event("assignment.created", assignment_id, issue_ref)
        if event["payload"].get("rework_of") != packet.get("rework_of"):
            raise ConflictError("Rework attempt differs from ownership event")
        if event["payload"].get("delivery_repository") != packet.get("delivery_repository"):
            raise ConflictError("Assignment delivery repository differs from ownership event")
        self._assert_marker_comments_consistent(
            issue_ref,
            f"<!-- madk:assignment:{assignment_id} -->",
            packet,
        )
        return packet

    def publish_handoff(
        self,
        report: dict[str, Any],
        *,
        actor_credential: str,
        actor_id: str | None = None,
    ) -> dict[str, Any]:
        _validate_handoff_report(report)
        # Historical reports remain readable. New immutable records must carry
        # the exact value a Leader can later confirm during release.
        checkpoint_sha = report["checkpoint_commit"]
        if not re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", checkpoint_sha):
            raise PolicyViolation("Handoff requires a full lowercase checkpoint SHA")
        config = self.load_project_config()
        actor, registry = self._authenticate_actor(actor_credential, actor_id)
        if report["project_id"] != config["project_id"]:
            raise PolicyViolation("Handoff Report project_id does not match Project MADK configuration")

        issue_ref = report["issue_ref"]
        self.get_issue(issue_ref, allow_closed=True)

        try:
            assignment_packet = self.get_assignment_packet(issue_ref, report["assignment_id"])
        except NotFoundError as exc:
            raise PolicyViolation(
                f"Cannot publish handoff for unknown Assignment {report['assignment_id']}"
            ) from exc
        if "acceptance_checklist" in report:
            validate_checklist(report["acceptance_checklist"], assignment_packet)
        if assignment_packet["project_id"] != config["project_id"]:
            raise PolicyViolation("Stored Assignment Packet belongs to another project")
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

        repository = self.delivery_repository(assignment_packet, config)
        commit = self.client.get_json(
            f"/repos/{_quote_repo(repository)}/commits/{quote(checkpoint_sha, safe='')}"
        )
        if not isinstance(commit, dict) or not isinstance(commit.get("sha"), str):
            raise PolicyViolation(
                f"Checkpoint commit {checkpoint_sha} could not be verified in {repository}"
            )
        if commit["sha"] != checkpoint_sha:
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
            actor_id=actor["agent_id"],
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
        comment_id, created, comment_report = self._ensure_issue_comment(
            issue_ref, marker, comment_body
        )
        return {
            "handoff_id": handoff_id,
            "issue_ref": issue_ref,
            "event_revision": revision,
            "handoff_path": handoff_path,
            "comment_id": comment_id,
            "comment_created": created,
            "comment_status": comment_report["status"],
            "comment_duplicate_ids": comment_report["duplicate_comment_ids"],
            "checkpoint_verified": True,
            "checkpoint_branch_verified": True,
            "branch_head_commit": branch_head_sha,
            "branch_compare_status": branch_compare_status,
        }

    def publish_delivery(
        self, report: dict[str, Any], pr_url: str, base: str, *, actor_credential: str
    ) -> dict[str, Any]:
        if not isinstance(report, dict):
            raise PolicyViolation("Expected a delivery report")
        _validate_id(report.get("assignment_id"), "assignment_id")
        if report.get("pr_url", pr_url) != pr_url or report.get("base", base) != base:
            raise PolicyViolation("Delivery report and reviewed PR target differ")
        document = dict(report, pr_url=pr_url, base=base)
        return delivery.process(self, report["assignment_id"], actor_credential, document=document)

    def verify_delivery(
        self, assignment_id: str, *, actor_credential: str
    ) -> dict[str, Any]:
        _validate_id(assignment_id, "assignment_id")
        return delivery.process(self, assignment_id, actor_credential)

    def release_handoff(
        self, handoff_id: str, *, stopped_session: str, checkpoint: str, actor_credential: str
    ) -> dict[str, Any]:
        _validate_id(handoff_id, "handoff_id")
        return delivery.release_handoff(
            self, handoff_id, actor_credential, stopped_session, checkpoint
        )

    def release_delivery(
        self, assignment_id: str, *, stopped_session: str, checkpoint: str, actor_credential: str
    ) -> dict[str, Any]:
        _validate_id(assignment_id, "assignment_id")
        return delivery.process(
            self, assignment_id, actor_credential, confirmation=(stopped_session, checkpoint)
        )

    def verify_transfer(
        self,
        issue_ref: str,
        assignment_id: str,
        handoff_id: str,
        session_id: str,
        *,
        actor_credential: str,
    ) -> dict[str, Any]:
        """Read-only preflight. The Leader still controls stop confirmation and leases."""
        self.require_private_project()
        config = self.load_project_config()
        actor, _ = self._authenticate_actor(actor_credential)
        self._load_session_for_actor(session_id, project_id=config["project_id"], actor=actor)
        self.get_issue(issue_ref, allow_closed=False)
        new = self.get_assignment_packet(issue_ref, assignment_id)
        worker = actor["agent_id"]
        leader = config["leader"]["agent_id"]
        if new.get("preferred_worker_agent_id") != worker:
            raise PolicyViolation("Replacement packet is assigned to another Worker")
        if worker == leader and config["leader"]["mode"] == "manager_only":
            raise PolicyViolation("Manager-only Leader cannot take over work")
        report = self.get_handoff_report(handoff_id)
        if report["issue_ref"] != issue_ref or report["project_id"] != config["project_id"]:
            raise PolicyViolation("Handoff belongs to another Issue or project")
        old_id = report["assignment_id"]
        if old_id == assignment_id or report["from_session_id"] == session_id:
            raise PolicyViolation("Transfer requires a new Assignment and Session")
        old = self.get_assignment_packet(issue_ref, old_id)
        previous = old.get("preferred_worker_agent_id")
        if not previous or previous == worker:
            raise PolicyViolation("Expected a different previous Worker")

        repository = self.delivery_repository(old, config)
        if self.delivery_repository(new, config).casefold() != repository.casefold():
            raise PolicyViolation("Transfer cannot change delivery repository")
        for packet in (old, new):
            if (
                packet["project_id"] != config["project_id"]
                or packet["branch"] != report["branch"]
                or packet["assignment_type"] != "active"
                or packet.get("created_by_leader") != leader
            ):
                raise PolicyViolation("Expected matching Active packets from the current Leader")

        # Normal artifact readers tolerate missing projections during retries.
        # A transfer must wait for all three publications to finish.
        for kind, key, artifact in (
            ("assignment", old_id, old),
            ("handoff", handoff_id, report),
            ("assignment", assignment_id, new),
        ):
            marker = f"<!-- madk:{kind}:{key} -->"
            check = self._inspect_marker_comments(issue_ref, marker, artifact)
            if len(check["comment_ids"]) != 1 or not check["equivalent_comment_ids"]:
                raise ConflictError("Incomplete Issue publication. Reconcile comments first.")

        head, _ = self._verify_checkpoint_branch_ancestry(
            repository, report["branch"], report["checkpoint_commit"]
        )
        if head != report["checkpoint_commit"]:
            raise ConflictError("Remote tip moved or checkpoint is abbreviated")

        history = [
            event
            for event in self.read_events()
            if event.get("aggregate_type") == "assignment"
            and isinstance(event.get("payload"), dict)
            and event["payload"].get("issue_ref") == issue_ref
        ]
        expected = [
            ("assignment.created", old_id, leader, {"preferred_worker_agent_id": previous}),
            (
                "assignment.handed_off",
                old_id,
                previous,
                {
                    "handoff_id": handoff_id,
                    "from_session_id": report["from_session_id"],
                    "checkpoint_commit": head,
                },
            ),
            ("assignment.created", assignment_id, leader, {"preferred_worker_agent_id": worker}),
        ]
        if len(history) < 3:
            raise ConflictError("Missing assignment history")
        for event, (kind, key, author, fields) in zip(history[-3:], expected, strict=True):
            fields["branch"] = report["branch"]
            if kind == "assignment.created":
                fields["assignment_type"] = "active"
            if (
                event.get("project_id") != config["project_id"]
                or event.get("event_type") != kind
                or event.get("aggregate_id") != key
                or event.get("actor_id") != author
                or any(event["payload"].get(k) != v for k, v in fields.items())
            ):
                raise ConflictError(
                    "Stale or inconsistent transfer history. Ask the Leader to review."
                )
        return {
            "packet": new,
            "report": report,
            "lease_granted": False,
            "requires_leader_confirmation": True,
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
            raise PolicyViolation(f"Stored Handoff Report {handoff_id} must be a JSON object")
        _validate_handoff_report(value)
        if value.get("handoff_id") != handoff_id:
            raise PolicyViolation("Stored Handoff Report ID does not match its file path")
        issue_ref = value["issue_ref"]
        if "acceptance_checklist" in value:
            packet = self.get_assignment_packet(issue_ref, value["assignment_id"])
            validate_checklist(value["acceptance_checklist"], packet)
        self._require_ownership_event(
            "assignment.handed_off",
            value["assignment_id"],
            issue_ref,
            child_id=handoff_id,
        )
        self._assert_marker_comments_consistent(
            issue_ref,
            f"<!-- madk:handoff:{handoff_id} -->",
            value,
        )
        return value

    def _require_ownership_event(
        self,
        event_type: str,
        aggregate_id: str,
        issue_ref: str,
        *,
        child_id: str | None = None,
    ) -> dict[str, Any]:
        matches = [
            event for event in self.read_events()
            if event.get("event_type") == event_type
            and event.get("aggregate_id") == aggregate_id
            and isinstance(event.get("payload"), dict)
            and event["payload"].get("issue_ref") == issue_ref
            and (child_id is None or event["payload"].get("handoff_id") == child_id)
        ]
        if not matches:
            raise PolicyViolation(
                f"Stored artifact has no authoritative {event_type} Ownership Event for {issue_ref}"
            )
        if len(matches) > 1:
            raise ConflictError(
                f"Multiple authoritative {event_type} Ownership Events reference {aggregate_id}"
            )

        return matches[0]

    def delivery_repository(self, packet, config=None) -> str:
        """Resolve code only from the Leader packet, never from a Worker report."""
        if config is None:
            config = self.load_project_config()
        repository = packet.get("delivery_repository", packet["issue_ref"].split("#")[0])
        allowed = {entry["full_name"].casefold() for entry in config["repositories"]}
        allowed.add(self.project_repository.casefold())
        if repository.casefold() not in allowed:
            raise PolicyViolation("Delivery repository is not allowed by Project configuration")
        return repository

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

    def _append_event(self, event: dict[str, Any], *, guard=None) -> int:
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

        # Refuse non-JSON numbers before migration or rollover can write anything.
        json.dumps(event, allow_nan=False)
        self.migrate_event_log()
        semantic_fields = (
            "event_type",
            "project_id",
            "aggregate_type",
            "aggregate_id",
            "actor_id",
            "payload",
        )

        for attempt in range(self.max_conflict_retries):
            manifest_file, manifest, partitions, existing = self._read_event_state()
            self._assert_legacy_source_unchanged(manifest)
            if event["project_id"] != manifest["project_id"]:
                raise PolicyViolation("Ownership Event project_id does not match the Event manifest")

            if guard:
                guard(existing)
            for current in existing:
                if current.get("idempotency_key") == event["idempotency_key"]:
                    if any(current.get(key) != event.get(key) for key in semantic_fields):
                        raise ConflictError(
                            f"Idempotency key {event['idempotency_key']} was reused for different event data"
                        )
                    return len(existing)
                if current.get("event_id") == event["event_id"]:
                    raise ConflictError(
                        f"Ownership Event ID {event['event_id']} already exists with another idempotency key"
                    )

            delivery.guard_transition(event, existing)
            active_partition, active_file = partitions[-1]
            if active_partition["state"] == "sealed":
                try:
                    self._rollover_event_partition(manifest_file, manifest, len(existing))
                except GitHubConflictError:
                    continue
                continue

            event_to_append = dict(event)
            event_to_append["expected_revision"] = len(existing)
            event_only_partition = {
                "schema_version": _EVENT_STORAGE_VERSION,
                "partition_id": active_partition["partition_id"],
                "project_id": manifest["project_id"],
                "first_revision": active_partition["first_revision"],
                "state": "open",
                "events": [event_to_append],
            }
            partition_limit = manifest["partition_size_limit_bytes"]
            if len(_serialize_json_document(event_only_partition).encode("utf-8")) > partition_limit:
                raise PolicyViolation(
                    f"Ownership Event {event['event_id']} is larger than the configured "
                    f"{partition_limit}-byte event partition limit"
                )

            updated_partition = dict(active_partition)
            updated_partition["events"] = [*active_partition["events"], event_to_append]
            updated_content = _serialize_json_document(updated_partition)
            if len(updated_content.encode("utf-8")) <= partition_limit:
                try:
                    self.client.put_contents(
                        self.project_repository,
                        _event_partition_path(active_partition["partition_id"]),
                        updated_content,
                        message=f"Record MADK event {event['event_id']}",
                        sha=active_file.sha,
                        branch=self.project_branch,
                    )
                    return len(existing) + 1
                except GitHubConflictError:
                    continue

            # Seal with the observed blob SHA. A stale writer that read this
            # partition before rollover will then fail its own SHA update.
            sealed_partition = dict(active_partition)
            sealed_partition["state"] = "sealed"
            try:
                self.client.put_contents(
                    self.project_repository,
                    _event_partition_path(active_partition["partition_id"]),
                    _serialize_json_document(sealed_partition),
                    message=f"Seal MADK event partition {active_partition['partition_id']}",
                    sha=active_file.sha,
                    branch=self.project_branch,
                )
            except GitHubConflictError:
                continue

            try:
                self._rollover_event_partition(manifest_file, manifest, len(existing))
            except GitHubConflictError:
                continue

        raise ConflictError(
            f"Could not append event after {self.max_conflict_retries} GitHub SHA conflicts"
        )

    def _write_immutable_json(
        self, path: str, document: dict[str, Any], message: str, *, before_write=None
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
            if before_write:
                before_write()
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

    def _matching_marker_comments(
        self, issue_ref: str, marker: str
    ) -> list[dict[str, Any]]:
        matches: list[dict[str, Any]] = []
        for comment in self.list_issue_comments(issue_ref):
            body = comment.get("body")
            if isinstance(body, str) and marker in body:
                comment_id = comment.get("id")
                if isinstance(comment_id, bool) or not isinstance(comment_id, int):
                    raise PolicyViolation(
                        f"GitHub returned a MADK marker comment without a valid ID for {issue_ref}"
                    )
                matches.append(comment)
        return sorted(matches, key=lambda item: item["id"])

    def _inspect_marker_comments(
        self,
        issue_ref: str,
        marker: str,
        expected_document: dict[str, Any],
    ) -> dict[str, Any]:
        equivalent_ids: list[int] = []
        conflicting_ids: list[int] = []
        for comment in self._matching_marker_comments(issue_ref, marker):
            comment_id = comment["id"]
            body = comment.get("body")
            try:
                if not isinstance(body, str):
                    raise PolicyViolation("Comment body is not text")
                payload = _extract_json_document(body, marker)
            except PolicyViolation:
                conflicting_ids.append(comment_id)
                continue
            if _canonical_json(payload) == _canonical_json(expected_document):
                equivalent_ids.append(comment_id)
            else:
                conflicting_ids.append(comment_id)
        equivalent_ids.sort()
        conflicting_ids.sort()
        return {
            "comment_ids": sorted(equivalent_ids + conflicting_ids),
            "equivalent_comment_ids": equivalent_ids,
            "conflicting_comment_ids": conflicting_ids,
            "duplicate_comment_ids": equivalent_ids[1:] if len(equivalent_ids) > 1 else [],
            "canonical_comment_id": equivalent_ids[0] if equivalent_ids else None,
        }

    def _assert_marker_comments_consistent(
        self,
        issue_ref: str,
        marker: str,
        expected_document: dict[str, Any],
    ) -> None:
        report = self._inspect_marker_comments(issue_ref, marker, expected_document)
        if report["conflicting_comment_ids"]:
            raise ConflictError(
                f"Conflicting MADK marker payloads for {marker}; "
                f"comment IDs: {report['conflicting_comment_ids']}. "
                "Run 'madk github reconcile-comments' before retrying."
            )
        if report["duplicate_comment_ids"]:
            raise ConflictError(
                f"Duplicate equivalent MADK marker comments for {marker}; "
                f"canonical comment ID {report['canonical_comment_id']}, "
                f"duplicate IDs {report['duplicate_comment_ids']}. "
                "Run 'madk github reconcile-comments' for a read-only report."
            )

    def _ensure_issue_comment(
        self, issue_ref: str, marker: str, body: str, *, before_post=None
    ) -> tuple[int, bool, dict[str, Any]]:
        expected_document = _extract_json_document(body, marker)
        before = self._inspect_marker_comments(issue_ref, marker, expected_document)
        if before["conflicting_comment_ids"]:
            raise ConflictError(
                f"Conflicting MADK marker payloads for {marker}; "
                f"comment IDs: {before['conflicting_comment_ids']}"
            )
        if before["equivalent_comment_ids"]:
            return (
                before["canonical_comment_id"],
                False,
                {
                    "status": "duplicate" if before["duplicate_comment_ids"] else "existing",
                    "duplicate_comment_ids": before["duplicate_comment_ids"],
                },
            )

        repository, issue_number, _ = self._resolve_issue_ref(issue_ref)
        if before_post is not None:
            before_post()
        response = self.client.post_json(
            f"/repos/{_quote_repo(repository)}/issues/{issue_number}/comments",
            {"body": body},
        )
        if (
            not isinstance(response, dict)
            or isinstance(response.get("id"), bool)
            or not isinstance(response.get("id"), int)
        ):
            raise PolicyViolation(f"GitHub did not return a comment ID for {issue_ref}")

        # Re-read after POST to detect a publisher that passed its marker lookup
        # before either concurrent publisher created its Issue comment.
        after = self._inspect_marker_comments(issue_ref, marker, expected_document)
        if after["conflicting_comment_ids"]:
            raise ConflictError(
                f"Conflicting MADK marker payloads appeared during publication for {marker}; "
                f"comment IDs: {after['conflicting_comment_ids']}"
            )
        if not after["equivalent_comment_ids"]:
            raise ConflictError(
                f"GitHub accepted comment {response['id']} but the marker is not visible yet; "
                "retry publication and run reconciliation if the state persists"
            )
        return (
            after["canonical_comment_id"],
            True,
            {
                "status": "duplicate" if after["duplicate_comment_ids"] else "created",
                "duplicate_comment_ids": after["duplicate_comment_ids"],
            },
        )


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


def _serialize_json_document(document: dict[str, Any]) -> str:
    return json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def _event_partition_path(partition_id: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", partition_id):
        raise PolicyViolation("Event partition ID is invalid")
    return f"{_EVENT_PARTITIONS_DIR}/{partition_id}.json"


def _parse_event_manifest(content: str) -> dict[str, Any]:
    try:
        manifest = load_event_json(content)
    except ValueError as exc:
        raise PolicyViolation("Event manifest is invalid JSON") from exc
    if not isinstance(manifest, dict):
        raise PolicyViolation("Event manifest must be a JSON object")
    if manifest.get("schema_version") != _EVENT_STORAGE_VERSION:
        raise PolicyViolation("Unsupported Event manifest schema_version")
    if manifest.get("storage_format") != "partitioned-json":
        raise PolicyViolation("Unsupported Event manifest storage_format")
    if not isinstance(manifest.get("project_id"), str) or not manifest["project_id"]:
        raise PolicyViolation("Event manifest project_id must be a non-empty string")
    limit = manifest.get("partition_size_limit_bytes")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 512 <= limit <= 512_000:
        raise PolicyViolation("Event manifest partition_size_limit_bytes is invalid")
    partitions = manifest.get("partitions")
    if (
        not isinstance(partitions, list)
        or not partitions
        or any(not isinstance(item, str) for item in partitions)
        or len(set(partitions)) != len(partitions)
    ):
        raise PolicyViolation("Event manifest partitions must be a non-empty unique string array")
    for partition_id in partitions:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", partition_id):
            raise PolicyViolation("Event manifest contains an invalid partition ID")
    if manifest.get("active_partition_id") != partitions[-1]:
        raise PolicyViolation("Event manifest active_partition_id must be its final partition")
    sequence = manifest.get("next_partition_sequence")
    if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
        raise PolicyViolation("Event manifest next_partition_sequence must be a positive integer")
    source_sha = manifest.get("legacy_source_sha")
    if source_sha is not None and (not isinstance(source_sha, str) or not source_sha):
        raise PolicyViolation("Event manifest legacy_source_sha must be a non-empty string or null")
    legacy_count = manifest.get("legacy_event_count")
    if isinstance(legacy_count, bool) or not isinstance(legacy_count, int) or legacy_count < 0:
        raise PolicyViolation("Event manifest legacy_event_count must be a non-negative integer")
    return manifest


def _parse_event_partition(content: str) -> dict[str, Any]:
    try:
        partition = load_event_json(content)
    except ValueError as exc:
        raise PolicyViolation("Event partition is invalid JSON") from exc
    if not isinstance(partition, dict):
        raise PolicyViolation("Event partition must be a JSON object")
    if partition.get("schema_version") != _EVENT_STORAGE_VERSION:
        raise PolicyViolation("Unsupported Event partition schema_version")
    if not isinstance(partition.get("partition_id"), str) or not partition["partition_id"]:
        raise PolicyViolation("Event partition partition_id must be a non-empty string")
    if not isinstance(partition.get("project_id"), str) or not partition["project_id"]:
        raise PolicyViolation("Event partition project_id must be a non-empty string")
    first_revision = partition.get("first_revision")
    if isinstance(first_revision, bool) or not isinstance(first_revision, int) or first_revision < 1:
        raise PolicyViolation("Event partition first_revision must be a positive integer")
    if partition.get("state") not in {"open", "sealed"}:
        raise PolicyViolation("Event partition state must be 'open' or 'sealed'")
    events = partition.get("events")
    if not isinstance(events, list) or any(not isinstance(item, dict) for item in events):
        raise PolicyViolation("Event partition events must be an array of JSON objects")
    return partition


def _validate_unique_event_history(events: list[dict[str, Any]]) -> None:
    event_ids: set[str] = set()
    idempotency_keys: set[str] = set()
    for event in events:
        event_id = event.get("event_id")
        idempotency_key = event.get("idempotency_key")
        if not isinstance(event_id, str) or not event_id:
            raise PolicyViolation("Ownership Event history contains an invalid event_id")
        if not isinstance(idempotency_key, str) or not idempotency_key:
            raise PolicyViolation("Ownership Event history contains an invalid idempotency_key")
        if event_id in event_ids:
            raise PolicyViolation(f"Ownership Event history contains duplicate event_id {event_id}")
        if idempotency_key in idempotency_keys:
            raise PolicyViolation(
                f"Ownership Event history contains duplicate idempotency_key {idempotency_key}"
            )
        event_ids.add(event_id)
        idempotency_keys.add(idempotency_key)


def _build_legacy_event_partitions(
    events: list[dict[str, Any]],
    *,
    project_id: str,
    legacy_sha: str | None,
    max_bytes: int,
) -> list[dict[str, Any]]:
    prefix = f"legacy-{legacy_sha[:12]}" if legacy_sha else "segment"
    partitions: list[dict[str, Any]] = []
    current_events: list[dict[str, Any]] = []
    first_revision = 1

    def make_partition(index: int, state: str, partition_events: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "schema_version": _EVENT_STORAGE_VERSION,
            "partition_id": f"{prefix}-{index:06d}",
            "project_id": project_id,
            "first_revision": first_revision,
            "state": state,
            "events": partition_events,
        }

    for event in events:
        candidate_events = [*current_events, event]
        candidate = make_partition(len(partitions) + 1, "open", candidate_events)
        if len(_serialize_json_document(candidate).encode("utf-8")) > max_bytes:
            if not current_events:
                raise PolicyViolation(
                    f"Legacy Ownership Event {event.get('event_id')} exceeds the configured "
                    f"{max_bytes}-byte event partition limit"
                )
            partitions.append(make_partition(len(partitions) + 1, "sealed", current_events))
            first_revision += len(current_events)
            current_events = [event]
            candidate = make_partition(len(partitions) + 1, "open", current_events)
            if len(_serialize_json_document(candidate).encode("utf-8")) > max_bytes:
                raise PolicyViolation(
                    f"Legacy Ownership Event {event.get('event_id')} exceeds the configured "
                    f"{max_bytes}-byte event partition limit"
                )
        else:
            current_events = candidate_events

    if current_events or not partitions:
        partitions.append(make_partition(len(partitions) + 1, "open", current_events))
    return partitions


def _parse_jsonl(content: str) -> list[dict[str, Any]]:
    # Match text-file iteration. str.splitlines() breaks legal JSON strings at U+2028 etc.
    try:
        return read_event_lines(StringIO(content, newline=None))
    except ValueError as exc:
        raise PolicyViolation(f"Invalid project event history: {exc}") from exc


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
    if "delivery_repository" in packet:
        repo = packet["delivery_repository"]
        if (not isinstance(repo, str)
                or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo)
                or any(part in {".", ".."} for part in repo.split("/"))):
            raise PolicyViolation("delivery_repository must use owner/name format")
    if packet["assignment_type"] not in {"active", "reserved", "rework"}:
        raise PolicyViolation("Assignment Packet assignment_type must be active, reserved, or rework")
    if isinstance(packet["points"], bool) or not isinstance(packet["points"], int) or packet["points"] not in _POINTS:
        raise PolicyViolation(f"Assignment Packet points must be one of {sorted(_POINTS)}")
    for key in ("scope", "out_of_scope", "acceptance_criteria", "dependencies", "tests", "delivery"):
        value = packet[key]
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            raise PolicyViolation(f"Assignment Packet {key} must be an array of strings")
    if "rework_of" in packet and not (
        isinstance(packet["rework_of"], str)
        and re.fullmatch(r"asg_[a-f0-9]{32}", packet["rework_of"])
    ):
        raise PolicyViolation("Invalid rework assignment reference")
    paths = packet.get("read_first", [])
    if not isinstance(paths, list) or any(
        not isinstance(path, str) or not path.strip()
        or re.search(r"[\\:\x00-\x1f]", path)
        or any(part in {"", ".", ".."} for part in path.split("/"))
        for path in paths
    ) or len(set(paths)) != len(paths):
        raise PolicyViolation("Use distinct repository-relative file paths in read_first")
    budget = packet.get("context_budget", 1)
    if type(budget) is not int or budget < 1:
        raise PolicyViolation("Set context_budget to a positive integer token count")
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
    if "delivery_repository" in report:
        raise PolicyViolation("Only the Assignment Packet may specify delivery_repository")
    validate_handoff_notes(report)
    if "acceptance_checklist" in report:
        validate_checklist(report["acceptance_checklist"])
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



def _issue_ref_from_payload(payload: dict[str, Any], *, referent: str) -> str:
    """Build a repository-qualified Issue ref from GitHub's response metadata."""
    repository_url = payload.get("repository_url")
    number = payload.get("number")
    if (
        not isinstance(repository_url, str)
        or not isinstance(number, int)
        or isinstance(number, bool)
        or number < 1
    ):
        raise PolicyViolation(f"GitHub returned incomplete repository/number metadata for {referent}")
    parsed = urlsplit(repository_url)
    if parsed.scheme not in {"https", "http"} or not parsed.netloc:
        raise PolicyViolation(f"GitHub returned an invalid repository URL for {referent}")
    segments = [unquote(part) for part in parsed.path.split("/") if part]
    try:
        repos_index = segments.index("repos")
        owner, name = segments[repos_index + 1 : repos_index + 3]
    except (ValueError, IndexError) as exc:
        raise PolicyViolation(f"GitHub returned an invalid repository URL for {referent}") from exc
    return validate_issue_ref(f"{owner}/{name}#{number}")



def _canonical_json(document: dict[str, Any]) -> str:
    return json.dumps(
        document,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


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
