"""Trusted host only. No environment, CLI or repository configuration inputs."""

import base64
import hashlib
import json
import logging
import math
import re
import time
from dataclasses import dataclass
from datetime import datetime
from threading import Lock
from urllib.request import HTTPSHandler, ProxyHandler, build_opener

from ..errors import NotFoundError
from ..github_client import GitHubApiError, GitHubClient, GitHubConflictError, NoRedirect
from . import BUSINESS, PROJECT, Denied, Installation, _id

LOG = logging.getLogger(__name__)


def _client(value):
    opener = build_opener(ProxyHandler({}), HTTPSHandler(), NoRedirect())
    return GitHubClient(value, opener=opener.open)


def _encode(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=")


def _jwt(key, app_id, now):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    if not isinstance(key, rsa.RSAPrivateKey) or key.key_size < 2048:
        raise Denied("invalid_key")
    header = {"alg": "RS256", "typ": "JWT"}
    claims = {"iss": str(app_id), "iat": now - 60, "exp": now + 480}
    body = b".".join(_encode(json.dumps(x).encode()) for x in (header, claims))
    signature = key.sign(body, padding.PKCS1v15(), hashes.SHA256())
    return (body + b"." + _encode(signature)).decode("ascii")


@dataclass(frozen=True, repr=False)
class _Binding:
    grant: Installation
    scope: frozenset[str]
    digest: bytes
    expires: float
    client: GitHubClient


class ServerBroker:
    """One host-approved installation. Discard and rebuild after revocation."""

    def __init__(self, grant, repositories, app_id, key, *, clock=time.time):
        if type(grant) is not Installation or not _id(app_id):
            raise Denied("invalid_context")
        names = dict(repositories)
        if (
            names.keys() != grant.business_ids | {grant.project_repository_id}
            or any(
                not _id(i)
                or not re.fullmatch(r"[\w-]+/[\w.-]+", v, re.ASCII)
                or v.split("/")[1] in (".", "..")
                for i, v in names.items()
            )
            or len({v.lower() for v in names.values()}) != len(names)
        ):
            raise Denied("invalid_repositories")
        self._names = names
        self._grant = grant
        self._key = key
        self._app_id = app_id
        self._clock = clock
        self._last = 0
        self._lock = Lock()
        self._cache = {}
        self._revoked = False
        self._client = _Router(self)

    @property
    def client(self):
        return self._client

    def revoke(self):
        with self._lock:
            self._revoked = True
            self._cache.clear()

    def _now(self):
        value = self._clock()
        if not math.isfinite(value) or value < self._last:
            raise Denied("invalid_clock")
        self._last = value
        return int(value)

    def _mint(self, scope, now):
        grant = self._grant
        ids = {grant.project_repository_id} if scope == PROJECT else grant.business_ids
        permissions = dict(item.split(":") for item in scope)
        app = _client(_jwt(self._key, self._app_id, now))
        result = app.post_json(
            f"/app/installations/{grant.installation_id}/access_tokens",
            {"repository_ids": sorted(ids), "permissions": permissions.copy()},
        )
        # GitHub can issue the token seconds after the request started.
        received = self._now()
        # GitHub normally omits installation_id. The authenticated endpoint binds it.
        identity = result.get("installation_id", grant.installation_id)
        repos = result["repositories"]
        expected = {i: self._names[i] for i in ids}
        expires = datetime.fromisoformat(result["expires_at"])
        value = result["token"]
        if (
            not _id(identity)
            or identity != grant.installation_id
            or result["permissions"] != permissions
            or result.get("repository_selection") != "selected"
            or len(repos) != len(ids)
            or any(not _id(r["id"]) for r in repos)
            or {r["id"]: r["full_name"] for r in repos} != expected
            or expires.tzinfo is None
            or not received + 60 < expires.timestamp() <= received + 3600
            or not isinstance(value, str)
            or not value.isascii()
            or not value.isprintable()
            or not value
            or " " in value
        ):
            raise Denied("invalid_mint")
        digest = hashlib.sha256(value.encode()).digest()
        if any(b.digest == digest for b in self._cache.values()):
            raise Denied("reused_token")
        return _Binding(grant, scope, digest, expires.timestamp(), _client(value))

    def _route(self, method, path):
        if method == "GET" and path == "/user":
            return PROJECT
        prefix, name, tail = path.split("/", 2)
        if prefix or name != "repos":
            raise Denied("invalid_path")
        owner, repo, *rest = tail.split("/", 2)
        target = f"{owner}/{repo}"
        suffix = rest[0] if rest else ""
        if target == self._names[self._grant.project_repository_id]:
            if method == "GET" and not rest:
                return PROJECT
            if (
                method in ("GET", "PUT")
                and re.fullmatch(r"contents/\.madk/[\w./-]+", suffix)
                and not {"", ".", ".."}.intersection(suffix.split("/"))
            ):
                return PROJECT
        elif target in self._names.values():
            if method == "GET" and not rest:
                return BUSINESS
            if method == "POST" and re.fullmatch(r"issues/[1-9]\d*/comments", suffix):
                return BUSINESS
            if (
                method == "GET"
                and re.fullmatch(
                    r"issues/[1-9]\d*(?:/(?:comments|parent|sub_issues))?|commits/[a-fA-F0-9]{7,64}"
                    r"|compare/[a-fA-F0-9]{7,64}\.\.\.[a-fA-F0-9]{7,64}"
                    r"|branches/(?:[\w.-]|%2F)+",
                    suffix,
                )
                and suffix.split("/")[-1] not in (".", "..")
            ):
                return BUSINESS
        raise Denied("invalid_route")

    def _dispatch(self, caller, method, path, params, payload):
        error = Denied("request_denied")
        dispatched = False
        with self._lock:
            try:
                if self._revoked or caller is not self.client:
                    raise error
                scope = self._route(method, path)
                now = self._now()
                bound = self._cache.get(scope)
                if bound is None or now >= bound.expires - 60:
                    bound = self._mint(scope, now)
                    LOG.info(
                        "broker mint installation=%d project=%s",
                        self._grant.installation_id,
                        scope == PROJECT,
                    )
                if (
                    bound.scope != scope
                    or bound.grant is not self._grant
                    or self._now() >= bound.expires - 60
                ):
                    raise error
                self._cache[scope] = bound
                dispatched = True
                result = bound.client.request_json(method, path, params=params, payload=payload)
            except Exception as exc:  # noqa: BLE001 - strip provider diagnostics
                probe = (
                    dispatched
                    and path == "/user"
                    and (
                        isinstance(exc, NotFoundError)
                        or isinstance(exc, GitHubApiError)
                        and exc.status_code == 403
                    )
                )
                if not probe:
                    self._cache.clear()
                # Only resource responses can signal absence or optimistic conflicts.
                if isinstance(exc, GitHubApiError) and exc.status_code in (401, 403):
                    if probe:
                        error = GitHubApiError("user unavailable", status_code=403)
                    else:
                        self._revoked = True
                elif dispatched and isinstance(exc, NotFoundError):
                    error = NotFoundError("resource unavailable")
                elif dispatched and isinstance(exc, GitHubConflictError):
                    error = GitHubConflictError(
                        "write conflict", status_code=exc.status_code, path=""
                    )
            else:
                LOG.info(
                    "broker allowed installation=%d project=%s",
                    self._grant.installation_id,
                    scope == PROJECT,
                )
                return result
        LOG.warning("broker denied installation=%d", self._grant.installation_id)
        raise error


class _Router(GitHubClient):
    """Reuse Contents codecs. Only the broker can reach credential-bearing clients."""

    def __init__(self, broker):
        self._broker = broker

    def request_json(self, method, path, *, params=None, payload=None):
        return self._broker._dispatch(self, method, path, params, payload)


def installation_for(client, repository):
    if type(client) is not _Router:
        return None
    broker = client._broker
    grant = broker._grant
    if (
        client is not broker.client
        or broker._revoked
        or repository != broker._names[grant.project_repository_id]
    ):
        raise Denied("invalid_context")
    return grant.installation_id
