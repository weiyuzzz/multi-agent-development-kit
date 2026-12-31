"""Project configuration loading and basic validation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .errors import PolicyViolation
from .planning import validate_plan

REQUIRED_PROJECT_FIELDS = {"schema_version", "project_id", "name", "leader", "repositories", "policies"}


def load_document(path: str | Path) -> dict[str, Any]:
    source = Path(path)
    raw = source.read_text(encoding="utf-8")
    if source.suffix.lower() == ".json":
        data = json.loads(raw)
    elif source.suffix.lower() in {".yml", ".yaml"}:
        try:
            import yaml  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError("YAML support requires `pip install madk-core[yaml]`") from exc
        data = yaml.safe_load(raw)
    else:
        raise ValueError("Supported configuration formats are .json, .yml, and .yaml")
    if not isinstance(data, dict):
        raise ValueError("Project configuration must be an object")
    return data


def validate_project_config(data: dict[str, Any], *, require_smoke: bool = False) -> list[str]:
    errors: list[str] = []
    missing = REQUIRED_PROJECT_FIELDS - data.keys()
    if missing:
        errors.append(f"Missing required fields: {', '.join(sorted(missing))}")
        return errors
    if data.get("schema_version") != "1.0":
        errors.append("schema_version must be '1.0'")
    if not isinstance(data.get("project_id"), str) or not data["project_id"].strip():
        errors.append("project_id must be a non-empty string")
    if not isinstance(data.get("name"), str) or not data["name"].strip():
        errors.append("name must be a non-empty string")
    leader = data.get("leader")
    if not isinstance(leader, dict) or not leader.get("agent_id"):
        errors.append("leader.agent_id is required")
    elif leader.get("mode") not in {
        "manager_only",
        "manager_and_worker_paused_management",
        "manager_and_worker_limited",
    }:
        errors.append("leader.mode must be a supported Leader/Worker mode")
    repos = data.get("repositories")
    if not isinstance(repos, list) or not repos:
        errors.append("repositories must contain at least one repository")
    else:
        seen_repositories: set[str] = set()
        for index, repo in enumerate(repos):
            full_name = repo.get("full_name") if isinstance(repo, dict) else None
            if not isinstance(full_name, str) or full_name.count("/") != 1 or any(not part for part in full_name.split("/")):
                errors.append(f"repositories[{index}].full_name must use owner/repository format")
            else:
                # Worker startup looks up one unambiguous entry, ignoring GitHub name case.
                key = full_name.casefold() if require_smoke else full_name
                if key in seen_repositories:
                    errors.append(f"repositories[{index}].full_name is duplicated: {full_name}")
                seen_repositories.add(key)
            if require_smoke and isinstance(repo, dict):
                branch = repo.get("default_branch")
                if not isinstance(branch, str) or not branch.strip():
                    errors.append(f"repositories[{index}].default_branch is required for Worker start")
                if "smoke_command" not in repo:
                    errors.append(f"repositories[{index}].smoke_command is required for Worker start")
            if isinstance(repo, dict) and "smoke_command" in repo:
                argv = repo["smoke_command"]
                if not isinstance(argv, list) or not argv or not all(
                    isinstance(arg, str) and arg.strip() and not set("\0\r\n").intersection(arg)
                    for arg in argv
                ):
                    errors.append(f"repositories[{index}].smoke_command needs nonempty argv strings")
    policies = data.get("policies")
    if not isinstance(policies, dict):
        errors.append("policies must be an object")
    else:
        if "dispatch" in policies:
            try:
                validate_plan(policies["dispatch"])
            except PolicyViolation as exc:
                errors.append(str(exc))
        if "lifecycle" in policies:
            from .lifecycle import validate
            try:
                validate(policies)
            except (PolicyViolation, ValueError, TypeError, KeyError, AttributeError):
                errors.append("Invalid lifecycle policy")
        if "outcome_control" in policies:
            from .control import project_state
            try:
                project_state(policies)
                allowed = {r["full_name"] for r in data["repositories"]}
                if any(i.split("#")[0] not in allowed for i in policies["dispatch"]["outcomes"]):
                    errors.append("Foreign outcome repository")
                targets = {repo.casefold() for repo in allowed}
                if any(task["delivery_repository"].casefold() not in targets
                       for task in policies["outcome_control"]["tasks"].values()
                       if "delivery_repository" in task):
                    errors.append("Foreign outcome delivery repository")
            except (PolicyViolation, ValueError, TypeError, KeyError, AttributeError):
                errors.append("Invalid outcome control")
        expected = {
            "max_active_per_worker": 1,
            "max_reserved_per_worker": 1,
            "account_usage_index": "global_registry",
            "max_active_per_account_per_project": 1,
            "cross_project_active_allowed": True,
            "leader_dispatch_mode": "serial_during_pr_review",
            "unknown_session_releases_lease": False,
        }
        for key, value in expected.items():
            if policies.get(key) != value:
                errors.append(f"policies.{key} must be {value!r} in protocol v1")
    return errors
