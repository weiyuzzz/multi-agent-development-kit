"""Project-scoped Agent identity validation for the GitHub adapter."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from typing import Any

from .errors import PolicyViolation

_AGENT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_ALLOWED_AGENT_FIELDS = {
    "agent_id",
    "account_id",
    "github_user_id",
    "github_installation_id",
    "github_login",
    "credential_sha256",
    "status",
    "display_name",
}


def generate_agent_credential() -> tuple[str, str]:
    """Return a one-time Agent secret and its repository-safe SHA-256 digest."""
    credential = secrets.token_urlsafe(32)
    return credential, hashlib.sha256(credential.encode("utf-8")).hexdigest()


def validate_agents_registry(registry: dict[str, Any]) -> list[str]:
    """Validate the project-local Agent registry without exposing credential values."""
    errors: list[str] = []
    if not isinstance(registry, dict):
        return ["Agent Registry must be an object"]
    if set(registry) - {"schema_version", "agents"}:
        errors.append("Agent Registry contains unsupported fields")
    if registry.get("schema_version") != "1.0":
        errors.append("Agent Registry schema_version must be '1.0'")
    agents = registry.get("agents")
    if not isinstance(agents, list):
        return errors + ["Agent Registry agents must be an array"]

    seen_ids: set[str] = set()
    seen_credentials: set[str] = set()
    for index, agent in enumerate(agents):
        prefix = f"agents[{index}]"
        if not isinstance(agent, dict):
            errors.append(f"{prefix} must be an object")
            continue
        unknown = set(agent) - _ALLOWED_AGENT_FIELDS
        if unknown:
            errors.append(f"{prefix} contains unsupported fields")

        agent_id = agent.get("agent_id")
        if not isinstance(agent_id, str) or not _AGENT_ID.fullmatch(agent_id):
            errors.append(f"{prefix}.agent_id must be a safe non-empty identifier")
        elif agent_id in seen_ids:
            errors.append(f"{prefix}.agent_id is duplicated")
        else:
            seen_ids.add(agent_id)

        account_id = agent.get("account_id")
        if not isinstance(account_id, str) or not account_id.strip():
            errors.append(f"{prefix}.account_id must be a non-empty string")

        github_user_id = agent.get("github_user_id")
        installation_id = agent.get("github_installation_id")
        has_user_identity = (
            not isinstance(github_user_id, bool)
            and isinstance(github_user_id, int)
            and github_user_id > 0
        )
        has_installation_identity = (
            not isinstance(installation_id, bool)
            and isinstance(installation_id, int)
            and installation_id > 0
        )
        if "github_user_id" in agent and not has_user_identity:
            errors.append(f"{prefix}.github_user_id must be a positive integer")
        if "github_installation_id" in agent and not has_installation_identity:
            errors.append(f"{prefix}.github_installation_id must be a positive integer")
        if has_user_identity == has_installation_identity:
            errors.append(
                f"{prefix} must set exactly one positive github_user_id or github_installation_id"
            )

        github_login = agent.get("github_login")
        if "github_login" in agent and (
            not isinstance(github_login, str) or not github_login.strip()
        ):
            errors.append(f"{prefix}.github_login must be a non-empty string when supplied")

        digest = agent.get("credential_sha256")
        if agent.get("status") == "pending":
            if "credential_sha256" in agent or not has_user_identity:
                errors.append(f"{prefix} pending enrollment requires a GitHub user and no digest")
        elif not isinstance(digest, str) or not _SHA256.fullmatch(digest):
            errors.append(f"{prefix}.credential_sha256 must be a lowercase SHA-256 hex digest")
        elif digest in seen_credentials:
            errors.append(f"{prefix}.credential_sha256 must be unique per Agent")
        else:
            seen_credentials.add(digest)

        if agent.get("status") not in ("enabled", "disabled", "pending"):
            errors.append(f"{prefix}.status must be 'pending', 'enabled' or 'disabled'")

        display_name = agent.get("display_name")
        if "display_name" in agent and (
            not isinstance(display_name, str) or not display_name.strip()
        ):
            errors.append(f"{prefix}.display_name must be a non-empty string when supplied")

    return errors


def resolve_authenticated_agent(
    registry: dict[str, Any],
    github_identity: dict[str, Any],
    credential: str,
) -> dict[str, Any]:
    """Resolve an Agent from a GitHub user or App installation plus its private secret."""
    errors = validate_agents_registry(registry)
    if errors:
        raise PolicyViolation("Invalid Project Agent Registry: " + "; ".join(errors))

    identity_type = github_identity.get("type") if isinstance(github_identity, dict) else None
    identity_id = github_identity.get("id") if isinstance(github_identity, dict) else None
    if identity_type not in {"user", "installation"}:
        raise PolicyViolation("GitHub did not return a supported authenticated identity")
    if isinstance(identity_id, bool) or not isinstance(identity_id, int) or identity_id <= 0:
        raise PolicyViolation("GitHub did not return a valid authenticated identity ID")
    login = github_identity.get("login") if identity_type == "user" else None
    if identity_type == "user" and (not isinstance(login, str) or not login.strip()):
        raise PolicyViolation("GitHub did not return a valid authenticated user login")
    if not isinstance(credential, str) or len(credential) < 32:
        raise PolicyViolation("A valid per-Agent credential is required")

    supplied_digest = hashlib.sha256(credential.encode("utf-8")).hexdigest()
    matches = [
        agent
        for agent in registry["agents"]
        if agent["status"] != "pending" and hmac.compare_digest(agent["credential_sha256"], supplied_digest)
    ]
    if len(matches) != 1:
        raise PolicyViolation("Caller is not authenticated as an Agent in this project")

    agent = matches[0]
    registered_identity_id = (
        agent.get("github_user_id")
        if identity_type == "user"
        else agent.get("github_installation_id")
    )
    if registered_identity_id != identity_id:
        raise PolicyViolation(
            "Agent credential does not match the authenticated GitHub identity"
        )
    if agent["status"] != "enabled":
        raise PolicyViolation("This Agent is disabled in the current project")

    return {
        **agent,
        "authenticated_identity_type": identity_type,
        "authenticated_identity_id": identity_id,
        "authenticated_github_user_id": identity_id if identity_type == "user" else None,
        "authenticated_github_login": login,
    }
