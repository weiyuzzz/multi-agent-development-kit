"""Supervised enrollment in a private, administrator-seeded JSON registry."""

import hashlib
import json
import subprocess
import sys
import time
from contextlib import contextmanager
from contextvars import ContextVar
from urllib.parse import urlencode, urlsplit

from .errors import PolicyViolation
from .github_client import GitHubApiError, GitHubClient, GitHubConflictError, NotFoundError
from .identity import (
    generate_agent_credential,
    resolve_authenticated_agent,
    validate_agents_registry,
)

REGISTRY = ".madk/agents.json"


_RETRY = ContextVar("madk_retry_reads", default=False)


@contextmanager
def resilient_reads():
    token = _RETRY.set(True)
    try:
        yield
    finally:
        _RETRY.reset(token)


def retry_reads_enabled():
    return _RETRY.get()


def transient_read(exc):
    return exc.method == "GET" and exc.status_code in (0, 408, 500, 502, 503, 504)


class ReadExhausted(GitHubApiError):
    """The supervised transport exhausted the retry budget for this GET."""


class GhClient(GitHubClient):
    """Keep authentication inside gh. Never extract a token or log a response body."""

    def __init__(self, timeout=30, *, background=False):
        # A console application can open a new window even when launched by pythonw.
        self._flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if background else 0
        self.timeout = timeout

    def request_json(self, method, path, *, params=None, payload=None):
        if not _RETRY.get() or method != "GET" or payload is not None:
            return self._request(method, path, params=params, payload=payload)
        for attempt in range(3):
            try:
                result = self._request(method, path, params=params)
                if attempt:
                    print("GitHub read recovered.", file=sys.stderr, flush=True)
                return result
            except GitHubApiError as exc:
                if not transient_read(exc):
                    raise
                if attempt == 2:
                    raise ReadExhausted(
                        "GitHub read unavailable",
                        method=method,
                        path=exc.path,
                        status_code=exc.status_code,
                    ) from None
                print(
                    f"Temporary GitHub read failure. Retry {attempt + 1}/2.",
                    file=sys.stderr,
                    flush=True,
                )
                time.sleep(2**attempt)

    def _request(self, method, path, *, params=None, payload=None):
        if not path.startswith("/") or path.startswith("//"):
            raise PolicyViolation("Expected a GitHub API path")
        endpoint = urlsplit(path).path
        if params:
            path += "?" + urlencode(params)
        command = ["gh", "api", "--hostname", "github.com", "--include", "--method", method, path]
        data = b""
        if payload is not None:
            command.extend(["--input", "-"])
            data = json.dumps(payload).encode()
        try:
            result = subprocess.run(
                command,
                input=data,
                capture_output=True,
                timeout=self.timeout,
                check=False,
                creationflags=self._flags,
            )
        except subprocess.TimeoutExpired:
            if method == "GET":
                raise GitHubApiError(
                    "gh read timed out", status_code=0, method=method, path=endpoint
                ) from None
            raise PolicyViolation("gh timed out. Verify remote state before retrying.") from None
        except OSError:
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
            raise GitHubConflictError("GitHub rejected update", status_code=status, path=endpoint)
        if result.returncode or not 200 <= status < 300:
            raise GitHubApiError(
                f"gh api failed (HTTP {status}). Check gh auth status and repository access.",
                status_code=status,
                method=method,
                path=endpoint,
            )
        try:
            return json.loads(body) if body else None
        except ValueError:
            raise GitHubApiError(
                "Invalid response from gh api", status_code=status, method=method, path=endpoint
            ) from None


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


def _authenticated_user(adapter):
    adapter.require_private_project()
    user = adapter.client.get_json("/user")
    if not isinstance(user, dict) or type(user.get("id")) is not int or not user.get("login"):
        raise PolicyViolation("Expected a signed-in GitHub user")
    return user


def _require_single_json_registry(adapter):
    adapter.load_project_config()
    for path in (".madk/agents.yml", ".madk/agents.yaml"):
        try:
            adapter.client.get_contents(
                adapter.project_repository, path, ref=adapter.project_branch
            )
        except NotFoundError:
            continue
        raise PolicyViolation("Device enrollment requires a single .madk/agents.json registry")


def _read_registry_agent(adapter, agent_id, user):
    """Return (blob, registry, agent) for the pre-approved entry, failing closed."""
    blob = adapter.client.get_contents(
        adapter.project_repository, REGISTRY, ref=adapter.project_branch
    )
    registry = json.loads(blob.content)
    if validate_agents_registry(registry):
        raise PolicyViolation("Invalid Project Agent registry")
    agent = next((a for a in registry["agents"] if a["agent_id"] == agent_id), None)
    if not agent or agent.get("github_user_id") != user["id"]:
        raise PolicyViolation("GitHub user does not match this pre-approved Agent")
    return blob, registry, agent


def _write_enrollment(adapter, blob, registry, agent_id):
    """Write the updated registry using optimistic concurrency.

    The caller must already have applied the digest/status update to
    ``registry``. Raises GitHubConflictError when the registry changed since
    ``blob`` was read.
    """
    if validate_agents_registry(registry):
        raise PolicyViolation("Invalid enrollment update")
    adapter.require_private_project()
    adapter.client.put_contents(
        adapter.project_repository,
        REGISTRY,
        json.dumps(registry, indent=2) + "\n",
        message=f"Enroll pre-approved MADK device {agent_id}",
        sha=blob.sha,
        branch=adapter.project_branch,
    )


def device_secret(adapter, agent_id, *, enroll=False):
    user = _authenticated_user(adapter)
    repo = adapter.project_repository
    service = f"madk:{repo.lower()}:{user['id']}:{agent_id}"
    _require_single_json_registry(adapter)
    candidate = None
    for _ in range(3):
        blob, registry, agent = _read_registry_agent(adapter, agent_id, user)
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
        try:
            _write_enrollment(adapter, blob, registry, agent_id)
        except GitHubConflictError:
            continue
        return candidate[0]
    raise PolicyViolation("Registry changed concurrently. Re-run enrollment to verify state.")


def environment_secret(adapter, agent_id, credential, github_token):
    """Enroll a pending Agent with a pre-provisioned environment credential.

    For headless hosts without a native credential store. The credential and
    the GitHub token come from the caller's environment (secret store); only
    the credential's SHA-256 digest is written to the registry. Unlike native
    enrollment this never reuses an enabled entry: only a pending entry can be
    claimed, and an existing digest is never overwritten.
    """
    if not isinstance(credential, str) or len(credential) < 32:
        raise PolicyViolation(
            "Environment credential is missing or too short. "
            "Provision MADK_AGENT_CREDENTIAL with at least 32 characters."
        )
    if not github_token:
        raise PolicyViolation("GitHub token environment variable 'GITHUB_TOKEN' is not set")
    if credential == github_token:
        raise PolicyViolation("Environment credential must differ from the GitHub token")
    digest = hashlib.sha256(credential.encode("utf-8")).hexdigest()
    user = _authenticated_user(adapter)
    _require_single_json_registry(adapter)
    binding = None
    for _ in range(3):
        blob, registry, agent = _read_registry_agent(adapter, agent_id, user)
        if agent["status"] != "pending":
            raise PolicyViolation(
                "Environment enrollment requires a pending Agent; "
                "enabled or disabled entries are never overwritten"
            )
        if binding is None:
            binding = agent.copy()
        elif agent != binding:
            raise PolicyViolation("Enrollment changed concurrently. Contact the administrator.")
        agent.update(credential_sha256=digest, status="enabled")
        if validate_agents_registry(registry):
            raise PolicyViolation("Invalid enrollment update")
        resolved = resolve_authenticated_agent(
            registry,
            {"type": "user", "id": user["id"], "login": user["login"]},
            credential,
        )
        if resolved["agent_id"] != agent_id:
            raise PolicyViolation("Environment credential does not resolve to this Agent")
        try:
            _write_enrollment(adapter, blob, registry, agent_id)
        except GitHubConflictError:
            continue
        return credential
    raise PolicyViolation("Registry changed concurrently. Re-run enrollment to verify state.")
