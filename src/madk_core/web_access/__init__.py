"""Offline, in-process Web authorization for the monitoring v1 read contract."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import Lock

from madk_core import monitoring


def _valid_id(value):
    return type(value) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", value)


def _denied():
    return {"schema_version": "1.0", "error": "forbidden"}


class Session:
    """Opaque identity handle. Only objects registered by this authority are valid."""

    __slots__ = ()


@dataclass(frozen=True)
class Grant:
    role: str
    projects: frozenset[str]

    def __post_init__(self):
        if (
            type(self.role) is not str
            or self.role not in ("admin", "leader")
            or type(self.projects) is not frozenset
            or not self.projects
            or not all(map(_valid_id, self.projects))
        ):
            raise ValueError("invalid grant")


class Authority:
    """Trusted mock provisioning and authentication. Never expose these methods as routes."""

    def __init__(self, *, leaders: dict[str, str], clock: Callable[[], datetime]):
        if not all(_valid_id(p) and _valid_id(s) for p, s in leaders.items()):
            raise ValueError("invalid leader mapping")
        self._leaders = dict(leaders)
        self._clock = clock
        self._last = None
        self._lock = Lock()
        self._grants: dict[str, Grant] = {}
        self._sessions: dict[Session, tuple[str, datetime]] = {}

    def _now(self):
        now = self._clock()
        if (
            type(now) is not datetime
            or now.tzinfo is not UTC
            or (self._last is not None and now < self._last)
        ):
            self._sessions.clear()
            raise ValueError("invalid clock")
        self._last = now
        return now

    def provision(self, subject: str, grant: Grant | None):
        """Replace trusted grants or revoke the subject and invalidate every old session."""
        if not _valid_id(subject) or (grant is not None and type(grant) is not Grant):
            raise ValueError("invalid provisioning")
        with self._lock:
            self._sessions = {k: v for k, v in self._sessions.items() if v[0] != subject}
            if grant is None:
                self._grants.pop(subject, None)
            else:
                self._grants[subject] = grant

    def issue(self, subject: str, *, ttl: timedelta) -> Session:
        """Simulate successful independent login for a server-verified subject."""
        with self._lock:
            if (
                not _valid_id(subject)
                or subject not in self._grants
                or type(ttl) is not timedelta
                or ttl <= timedelta()
            ):
                raise ValueError("invalid session")
            handle = Session()
            self._sessions[handle] = (subject, self._now() + ttl)
            return handle

    def logout(self, handle: Session):
        with self._lock:
            if type(handle) is Session:
                self._sessions.pop(handle, None)

    def authorize(self, handle: Session, project: str) -> str | None:
        """Return a trusted UTC query timestamp at the authorization check."""
        with self._lock:
            if (
                type(handle) is not Session
                or handle not in self._sessions
                or not _valid_id(project)
            ):
                return None
            now = self._now()
            subject, expires = self._sessions[handle]
            if now >= expires:
                del self._sessions[handle]
                return None
            grant = self._grants.get(subject)
            if not grant or project not in grant.projects:
                return None
            if grant.role == "leader" and self._leaders.get(project) != subject:
                return None
            return now.isoformat().replace("+00:00", "Z")


class ReadAPI:
    """The only request entry point. Identity and snapshot are server-side dependencies."""

    def __init__(self, authority: Authority, snapshot: dict):
        self._authority = authority
        self._snapshot = snapshot

    def read(self, request: dict, *, session: Session | None = None) -> dict:
        if type(request) is not dict:
            return _denied()
        request = request.copy()
        if (
            request.keys() - {"method", "project_id", "resource", "detail_id"}
            or not all(type(v) is str for v in request.values())
            or request.get("method") != "GET"
        ):
            return _denied()
        project = request.get("project_id")
        resource = request.get("resource")
        detail = request.get("detail_id")
        if resource not in ("summary", "workers", "assignments", "sessions") or (
            detail is not None
            and (resource not in ("assignments", "sessions") or not _valid_id(detail))
        ):
            return _denied()
        try:
            as_of = self._authority.authorize(session, project)
            if as_of is None:
                return _denied()
            result = monitoring.query(
                self._snapshot,
                project,
                resource,
                as_of=as_of,
                authorized_projects=frozenset({project}),
                detail_id=detail,
            )
            if "error" in result or result["project_id"] != project:
                return _denied()
            return result
        except Exception:  # noqa: BLE001 - no upstream error text in the Web response
            return _denied()
