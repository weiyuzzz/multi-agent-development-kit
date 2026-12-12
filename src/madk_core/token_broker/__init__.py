"""Offline GitHub App policy model. No JWT, bearer credential or network transport."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from threading import Lock
from time import time
from weakref import WeakSet

LOG = logging.getLogger(__name__)
PROJECT = frozenset({"metadata:read", "contents:write"})
BUSINESS = frozenset({"metadata:read", "contents:read", "issues:write"})
PROJECT_OPS = frozenset({"get_contents", "put_contents"})
BUSINESS_OPS = frozenset(
    {
        "get_issue",
        "list_comments",
        "post_comment",
        "get_parent",
        "list_sub_issues",
        "get_commit",
        "get_branch",
        "compare",
    }
)


class Denied(Exception):
    """Fixed public error codes only."""


def _id(value):
    return type(value) is int and value > 0


def _ids(values):
    return type(values) is frozenset and bool(values) and all(map(_id, values))


@dataclass(frozen=True)
class Installation:
    """Synthetic server-side grant, never constructed from a client request."""

    installation_id: int
    project_repository_id: int
    business_ids: frozenset[int]
    permissions: frozenset[str]

    def __post_init__(self):
        if (
            not _id(self.installation_id)
            or not _id(self.project_repository_id)
            or not _ids(self.business_ids)
            or self.project_repository_id in self.business_ids
        ):
            raise Denied("invalid_installation")
        if type(self.permissions) is not frozenset or self.permissions != PROJECT | {
            "issues:write"
        }:
            raise Denied("invalid_grant")


@dataclass(frozen=True)
class Scope:
    repositories: frozenset[int]
    permissions: frozenset[str]


@dataclass(frozen=True, eq=False, repr=False)
class _Ticket:
    installation_id: int
    scope: Scope
    expires_at: int


class MockIssuer:
    """Identity of the exact object stands in for a minted token."""

    def __init__(self, installation: Installation):
        if type(installation) is not Installation:
            raise Denied("missing_installation")
        self.installation = installation
        self.revoked = False
        self._issued = WeakSet()

    def mint(self, scope: Scope, now: int) -> _Ticket:
        grant = self.installation
        if (
            self.revoked
            or type(scope) is not Scope
            or not _ids(scope.repositories)
            or type(scope.permissions) is not frozenset
            or scope
            not in (
                Scope(frozenset({grant.project_repository_id}), PROJECT),
                Scope(grant.business_ids, BUSINESS),
            )
        ):
            raise Denied("invalid_scope")
        ticket = _Ticket(grant.installation_id, scope, now + 3600)
        self._issued.add(ticket)
        return ticket

    def recognizes(self, ticket: _Ticket) -> bool:
        return not self.revoked and ticket in self._issued

    def revoke(self):
        self.revoked = True
        self._issued.clear()


class Client:
    """Opaque handle. A copied or independently constructed handle has no authority."""

    def __init__(self, broker):
        self._broker = broker

    def call(self, operation: str, repository_id: int):
        return self._broker.dispatch(self, operation, repository_id)


@dataclass(frozen=True)
class Observation:
    operation: str
    repository_id: int
    expires_at: int


class Broker:
    """Trusted composition root for one project and its exact business allowlist."""

    def __init__(
        self,
        issuer: MockIssuer,
        *,
        clock: Callable[[], float] = time,
    ):
        if not isinstance(issuer, MockIssuer):
            raise Denied("missing_issuer")
        self._grant = issuer.installation
        if type(self._grant) is not Installation:
            raise Denied("missing_installation")
        self._issuer = issuer
        self._clock = clock
        self._lock = Lock()
        self._project = Client(self)
        self._business = Client(self)
        self._routes = {
            self.project: (
                Scope(frozenset({self._grant.project_repository_id}), PROJECT),
                PROJECT_OPS,
            ),
            self.business: (Scope(self._grant.business_ids, BUSINESS), BUSINESS_OPS),
        }
        self._cache = {}
        self._last_time = 0

    @property
    def project(self):
        return self._project

    @property
    def business(self):
        return self._business

    def _now(self):
        value = self._clock()
        if type(value) not in (int, float) or value < self._last_time:
            raise Denied("invalid_clock")
        seconds = int(value)
        self._last_time = value
        return seconds

    def _authorize(self, client, operation, repository_id):
        if type(client) is not Client or client not in self._routes:
            raise Denied("missing_context")
        scope, allowed = self._routes[client]
        if type(operation) is not str or operation not in allowed:
            raise Denied("wrong_operation")
        if not _id(repository_id) or repository_id not in scope.repositories:
            raise Denied("wrong_repository")
        if self._issuer.installation is not self._grant or self._issuer.revoked:
            raise Denied("inactive_installation")

        now = self._now()
        ticket = self._cache.get(client)
        if ticket is None or now >= ticket.expires_at - 60:
            self._cache.pop(client, None)
            ticket = self._issuer.mint(scope, now)
        if (
            type(ticket) is not _Ticket
            or self._issuer.installation is not self._grant
            or self._issuer.recognizes(ticket) is not True
            or not _id(ticket.installation_id)
            or ticket.installation_id != self._grant.installation_id
            or type(ticket.scope) is not Scope
            or type(ticket.scope.permissions) is not frozenset
            or ticket.scope != scope
            or not _ids(ticket.scope.repositories)
            or type(ticket.expires_at) is not int
            or not self._now() < ticket.expires_at <= now + 3600
        ):
            raise Denied("invalid_binding")
        self._cache[client] = ticket
        return Observation(operation, repository_id, ticket.expires_at)

    def dispatch(self, client: Client, operation: str, repository_id: int) -> Observation:
        with self._lock:
            try:
                result = self._authorize(client, operation, repository_id)
            except Exception:  # noqa: BLE001 - sanitize arbitrary provider failures
                # Neither issuer exceptions nor caller-controlled values enter diagnostics.
                self._cache.clear()
            else:
                LOG.info("broker allowed operation=%s", result.operation)
                return result
        LOG.warning("broker denied")
        raise Denied("request_denied")
