"""Supervised enrollment in a private, administrator-seeded JSON registry."""

import hashlib
import json
import subprocess
import sys
from urllib.parse import urlencode

from .errors import PolicyViolation
from .github_client import GitHubApiError, GitHubClient, GitHubConflictError, NotFoundError
from .identity import generate_agent_credential, validate_agents_registry

REGISTRY = ".madk/agents.json"


class GhClient(GitHubClient):
    """Keep authentication inside gh. Never extract a token or log a response body."""

    def __init__(self, timeout=30):
        self.timeout = timeout

    def request_json(self, method, path, *, params=None, payload=None):
        if not path.startswith("/") or path.startswith("//"):
            raise PolicyViolation("Expected a GitHub API path")
        if params:
            path += "?" + urlencode(params)
        command = ["gh", "api", "--hostname", "github.com", "--include", "--method", method, path]
        data = b""
        if payload is not None:
            command.extend(["--input", "-"])
            data = json.dumps(payload).encode()
        try:
            result = subprocess.run(
                command, input=data, capture_output=True, timeout=self.timeout, check=False
            )
        except (OSError, subprocess.TimeoutExpired):
            raise PolicyViolation(
                "Cannot run gh api. Check gh installation and connectivity."
            ) from None
        headers, _, body = result.stdout.replace(b"\r\n", b"\n").partition(b"\n\n")
        parts = headers.split(b"\n", 1)[0].split()
        status = (
            int(parts[1])
            if len(parts) > 1 and parts[0].startswith(b"HTTP/") and parts[1].isdigit()
            else 0
        )
        if status == 404:
            raise NotFoundError("GitHub resource not found or inaccessible")
        if status in (409, 422):
            raise GitHubConflictError("GitHub rejected update", status_code=status, path=path)
        if result.returncode or not 200 <= status < 300:
            raise GitHubApiError(
                f"gh api failed (HTTP {status}). Check gh auth status and repository access."
            )
        try:
            return json.loads(body) if body else None
        except ValueError:
            raise GitHubApiError("Invalid response from gh api") from None


def native_store():
    try:
        if sys.platform == "darwin":
            from keyring.backends.macOS import Keyring
        elif sys.platform == "win32":
            from keyring.backends.Windows import WinVaultKeyring as Keyring
        elif sys.platform.startswith("linux"):
            from keyring.backends.SecretService import Keyring
        else:
            raise RuntimeError
        return Keyring()
    except Exception:  # noqa: BLE001 - backend exceptions can include sensitive values
        raise PolicyViolation(
            "Install madk-core[device] and unlock the native credential store."
        ) from None


def _stored(service, digest, new_secret=None):
    # A distinct slot per digest prevents simultaneous contenders overwriting the winner.
    try:
        service = f"{service}:{digest}"
        store = native_store()
        value = store.get_password(service, digest)
        if value is None and new_secret is not None:
            store.set_password(service, digest, new_secret)
            value = store.get_password(service, digest)
        if not value or hashlib.sha256(value.encode()).hexdigest() != digest:
            raise ValueError
        return value
    except Exception:  # noqa: BLE001 - backend exceptions can include sensitive values
        raise PolicyViolation(
            "Native credential missing, locked or mismatched. No plaintext fallback."
        ) from None


def device_secret(adapter, agent_id, *, enroll=False):
    adapter.require_private_project()
    user = adapter.client.get_json("/user")
    if not isinstance(user, dict) or type(user.get("id")) is not int or not user.get("login"):
        raise PolicyViolation("Expected a signed-in GitHub user")
    repo = adapter.project_repository
    service = f"madk:{repo.lower()}:{user['id']}:{agent_id}"
    adapter.load_project_config()
    for path in (".madk/agents.yml", ".madk/agents.yaml"):
        try:
            adapter.client.get_contents(repo, path, ref=adapter.project_branch)
        except NotFoundError:
            continue
        raise PolicyViolation("Device enrollment requires a single .madk/agents.json registry")
    candidate = None
    for _ in range(3):
        blob = adapter.client.get_contents(repo, REGISTRY, ref=adapter.project_branch)
        registry = json.loads(blob.content)
        if validate_agents_registry(registry):
            raise PolicyViolation("Invalid Project Agent registry")
        agent = next((a for a in registry["agents"] if a["agent_id"] == agent_id), None)
        if not agent or agent.get("github_user_id") != user["id"]:
            raise PolicyViolation("GitHub user does not match this pre-approved Agent")
        if agent["status"] == "enabled":
            return _stored(service, agent["credential_sha256"])
        if not enroll or agent["status"] != "pending":
            raise PolicyViolation("Device is not pending enrollment or is disabled")
        if candidate is None:
            binding = agent.copy()
            candidate = generate_agent_credential()
            _stored(service, candidate[1], candidate[0])
        elif agent != binding:
            raise PolicyViolation("Enrollment changed concurrently. Contact the administrator.")
        agent.update(credential_sha256=candidate[1], status="enabled")
        if validate_agents_registry(registry):
            raise PolicyViolation("Invalid enrollment update")
        adapter.require_private_project()
        try:
            adapter.client.put_contents(
                repo,
                REGISTRY,
                json.dumps(registry, indent=2) + "\n",
                message=f"Enroll pre-approved MADK device {agent_id}",
                sha=blob.sha,
                branch=adapter.project_branch,
            )
        except GitHubConflictError:
            continue
        return candidate[0]
    raise PolicyViolation("Registry changed concurrently. Re-run enrollment to verify state.")
