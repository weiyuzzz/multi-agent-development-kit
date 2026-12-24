"""Explicitly started loopback HTTP adapter with optional cached MADK progress."""

import json
import re
import secrets
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer
from threading import Lock, Thread

from madk_core.web_access import Authority, Grant, ReadAPI

from .dashboard import BROWSER_HEADERS, CSP, load_build, same_origin
from .pairing import FILES, HEADER, PAIR_CSP, PROGRESS, Pairing
from .progress import read_snapshot
from .reviews import MAX_AGE, REVIEWS, read_reviews
from .status import read_status
from .writes import MAX_BODY, parse_body

_ID = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}"
_ROUTE = re.compile(
    rf"/v1/projects/({_ID})/(summary|progress|agents|workers|assignments|sessions)(?:/({_ID}))?"
)
_STATUS_ROUTE = re.compile(rf"/v1/projects/({_ID})/(status|workers|assignments)(?:/({_ID}))?")
_WRITE_ROUTE = re.compile(rf"/v1/projects/({_ID})/(dispatch/(?:pause|resume)|quota)")
_HEADERS = {"host", "authorization", "accept", "accept-encoding", "user-agent", "connection"}
_FORBIDDEN = {"schema_version": "1.0", "error": "forbidden"}
_TTL = timedelta(seconds=60)


def _snapshot():
    rows = {key: [] for key in ("projects", "workers", "assignments", "sessions")}
    for name in ("alpha", "beta"):
        rows["projects"].append({"project_id": name})
        worker = {"project_id": name, "agent_id": f"{name}-worker"}
        rows["workers"].append(dict(worker, membership="enabled", assignment_id="task"))
        link = dict(worker, assignment_id="task", session_id="run")
        rows["assignments"].append(
            dict(link, issue_ref=f"demo/{name}#1", status="active", lease_status="held")
        )
        rows["sessions"].append(dict(link, status="active"))
    return rows


class _Handles:
    def __init__(self, port, authority):
        self.port = port
        self._auth = authority
        self._lock = Lock()
        self._sessions = {}
        self._closed = False

    def grant(self, subject: str) -> str:
        """Issue one short-lived opaque handle per verified subject, rotating on reuse."""
        with self._lock:
            if self._closed:
                raise RuntimeError("closed")
            session = self._auth.issue(subject, ttl=_TTL)
            if subject in self._sessions:
                self._auth.logout(self._sessions[subject][1])
            token = secrets.token_urlsafe(32)
            self._sessions[subject] = (token, session)
            return token

    def revoke(self, subject: str):
        with self._lock:
            entry = self._sessions.pop(subject, None)
            if entry:
                self._auth.logout(entry[1])

    def _close(self):
        with self._lock:
            self._closed = True
            for _, session in self._sessions.values():
                self._auth.logout(session)
            self._sessions.clear()

    def _session_subject(self, header):
        match = re.fullmatch(r"Bearer ([A-Za-z0-9_-]{43})", header or "")
        if not match:
            return None, None
        with self._lock:
            for subject, (token, session) in self._sessions.items():
                if secrets.compare_digest(token, match[1]):
                    return session, subject
        return None, None

    def _write(self, header, project_id, action, body):
        ops = getattr(self, "write_ops", None)
        if ops is None:
            return _FORBIDDEN
        session, subject = self._session_subject(header)
        if session is None or self._auth.authorize(session, project_id) is None:
            return _FORBIDDEN
        if action == "quota":
            result = ops.quota(subject, project_id, body)
        else:
            result = ops.dispatch_pause(subject, project_id, action.endswith("pause"))
        return result or _FORBIDDEN

    def _read(self, header, request):
        match = re.fullmatch(r"Bearer ([A-Za-z0-9_-]{43})", header)
        if not match:
            return _FORBIDDEN
        with self._lock:
            session = next(
                (s for t, s in self._sessions.values() if secrets.compare_digest(t, match[1])), None
            )
        try:
            return self._query(session, request) or _FORBIDDEN
        except Exception:  # noqa: BLE001
            # Clock and data-source failures may contain private details.
            return _FORBIDDEN


class _Status(_Handles):
    _route = _STATUS_ROUTE

    def __init__(self, port, authority, load_snapshot):
        super().__init__(port, authority)
        self._load_snapshot = load_snapshot

    def _query(self, session, request):
        return read_status(self._auth, self._load_snapshot, session, request)


class Demo(_Handles):
    """Trusted console controls. No HTTP endpoints for provisioning or login."""

    _route = _ROUTE

    def __init__(self, port, clock, cache_dir=None):
        self._cache_dir = cache_dir
        super().__init__(port, Authority(leaders={"alpha": "alice", "beta": "bob"}, clock=clock))
        for name, project in (("alice", "alpha"), ("bob", "beta")):
            self._auth.provision(name, Grant("leader", frozenset({project})))
        projects = {"alpha", "beta"}
        if cache_dir is not None:
            projects.add("madk")
        self._auth.provision("operator", Grant("admin", frozenset(projects)))
        self._api = ReadAPI(self._auth, _snapshot())

    def _query(self, session, request):
        if request["resource"] == "progress":
            if self._cache_dir is None or request["project_id"] != "madk" or "detail_id" in request:
                return _FORBIDDEN
            if self._auth.authorize(session, "madk") is None:
                return _FORBIDDEN
            return read_snapshot(self._cache_dir)
        return self._api.read(request, session=session)


class _Handler(BaseHTTPRequestHandler):
    timeout = 2

    def log_message(self, *args):
        # Request lines and headers must never reach the default stderr access log.
        pass

    def _reply(self, status, result):
        payload = json.dumps(result, allow_nan=False).encode()
        self._send(status, "application/json", payload)

    def _send(self, status, mime, payload):
        self.close_connection = True
        self.send_response_only(status)
        self.send_header("Content-Type", mime)
        if self.server.files:
            self.send_header(
                "Content-Security-Policy", PAIR_CSP if getattr(self, "path", "") in FILES else CSP
            )
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        if hasattr(self, "review_status"):
            self.send_header("X-MADK-Review-Status", self.review_status)
            self.send_header("X-MADK-Review-Max-Age", str(MAX_AGE))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Connection", "close")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)

    def send_error(self, code, message=None, explain=None):
        # Also sanitize parser errors and unsupported verbs, including malformed URLs.
        self._reply(405 if code == 501 else 400, _FORBIDDEN)

    def do_POST(self):
        demo = self.server.demo
        write = _WRITE_ROUTE.fullmatch(self.path)
        if write and getattr(demo, "write_ops", None) is not None:
            keys = [k.lower() for k in self.headers]
            length = self.headers.get("Content-Length", "")
            if (
                self.requestline != f"POST {self.path} HTTP/1.1"
                or self.headers.defects
                or set(keys) - (_HEADERS | {"content-length", "content-type"})
                or len(keys) != len(set(keys))
                or self.headers.get("Host") != f"127.0.0.1:{demo.port}"
                or not length.isdigit()
                or int(length) > MAX_BODY
            ):
                self._reply(400, _FORBIDDEN)
                return
            body = parse_body(self.rfile.read(int(length))) if int(length) else {}
            if body is None:
                self._reply(400, _FORBIDDEN)
                return
            result = demo._write(
                self.headers.get("Authorization", ""), write[1], write[2], body
            )
            self._reply(403 if "error" in result else 200, result)
            return
        pairing = demo.pairing
        proposal = self.path == "/v1/workbench/proposals" and getattr(demo.project_source, "management", None)
        if not pairing or (not proposal and self.path not in ("/pair/request", "/pair/logout")):
            self._reply(405, _FORBIDDEN)
            return
        keys = [k.lower() for k in self.headers]
        logout = self.path == "/pair/logout"
        allowed = (_HEADERS - {"authorization"}) | BROWSER_HEADERS | {"content-length"}
        length = self.headers.get("Content-Length", "")
        if proposal:
            if (not re.fullmatch("[1-9][0-9]{0,3}", length) or int(length) > MAX_BODY
                    or self.headers.get("Content-Type") != "application/json"):
                self._reply(400, _FORBIDDEN)
                return
            allowed.add("content-type")

        def reject(status):
            self._reply(status, _FORBIDDEN)
            if proposal:
                # Windows can reset the connection with unread POST bytes. Drain
                # only the bounded proposal body after replying, without parsing it.
                try:
                    self.connection.settimeout(0.1)
                    self.rfile.read1(int(length))
                except OSError:
                    pass

        if logout or proposal:
            allowed.add(HEADER.lower())
        origin = f"http://127.0.0.1:{demo.port}"
        if (
            self.requestline != f"POST {self.path} HTTP/1.1"
            or self.headers.defects
            or set(keys) - allowed
            or len(keys) != len(set(keys))
            or (not proposal and length != "0")
            or self.headers.get("Host") != f"127.0.0.1:{demo.port}"
            or self.headers.get("Origin") != origin
            or self.headers.get("Sec-Fetch-Site") != "same-origin"
            or not same_origin(self.headers, demo.port)
        ):
            reject(400)
            return
        if proposal:
            key = self.headers.get(HEADER, "")
            def authorized():
                return pairing.authorized(key, workbench=True)

            if not authorized() or demo.project_source.failed:
                reject(403)
                return
            body = parse_body(self.rfile.read(int(length)))
            result = proposal.propose(demo.project_source.previous, body, authorized)
            self._reply(202 if result else 409, result or {"error":"rejected"})
            return
        if logout:
            result = {"ok": True} if pairing.logout(self.headers.get(HEADER, "")) else None
        else:
            result = pairing.request()
        self._reply(200 if result else 403, result or _FORBIDDEN)

    def do_GET(self):
        demo = self.server.demo
        keys = [k.lower() for k in self.headers]
        route = demo._route.fullmatch(self.path)
        files = self.server.files
        asset = files.get(self.path)
        allowed = _HEADERS | BROWSER_HEADERS if files else _HEADERS
        session = self.headers.get(HEADER)
        workbench = self.path == "/v1/workbench" and demo.project_source is not None
        reviews = self.path == REVIEWS and self.server.review_dir is not None
        if (
            demo.pairing
            and (self.path == PROGRESS or reviews or workbench)
            and "Authorization" not in self.headers
        ):
            allowed = allowed | {HEADER.lower()}
        if (
            (session is not None and self.headers.get("Sec-Fetch-Site") != "same-origin")
            or (not route and not asset and not reviews and not workbench)
            or (files and not same_origin(self.headers, demo.port))
            or self.request_version not in ("HTTP/1.0", "HTTP/1.1")
            or self.requestline != f"GET {self.path} {self.request_version}"
            or self.headers.defects
            or set(keys) - allowed
            or len(set(keys)) != len(keys)
            or self.headers.get("Host") != f"127.0.0.1:{demo.port}"
        ):
            self._reply(400, _FORBIDDEN)
            return
        if workbench:
            if not session or not demo.pairing.authorized(session, workbench=True):
                self._reply(403, _FORBIDDEN)
                return
            try:
                snapshot = demo.project_source()
            except Exception:  # noqa: BLE001 - do not disclose private upstream errors
                self._reply(503, {"error": "unavailable"})
                return
            # A private GitHub read can outlive the grant.
            if not demo.pairing.authorized(session, workbench=True):
                self._reply(403, _FORBIDDEN)
                return
            self._reply(200, snapshot)
            return
        if reviews:
            if not session or not demo.pairing.authorized(session, reviews=True):
                self._reply(403, _FORBIDDEN)
                return
            status, self.review_status, report = read_reviews(
                self.server.review_dir, self.server.clock
            )
            self._reply(status, report)
            return
        if asset:
            self._send(200, *asset)
            return
        project, resource, detail = route.groups()
        request = {
            "method": "GET",
            "project_id": project,
            "resource": "workers" if resource == "agents" else resource,
        }
        if detail is not None:
            request["detail_id"] = detail
        if session is not None:
            result = (
                read_snapshot(demo._cache_dir) if demo.pairing.authorized(session) else _FORBIDDEN
            )
        else:
            result = demo._read(self.headers.get("Authorization", ""), request)
        self._reply(403 if "error" in result else 200, result)


class _Server(ThreadingHTTPServer):
    daemon_threads = False
    request_queue_size = 32

    def server_bind(self):
        # HTTPServer.server_bind calls getfqdn even for a numeric loopback address.
        # The demo needs no DNS and must become ready before console input.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address

    def handle_error(self, request, client_address):
        # Drop broken connections without exposing parser or transport diagnostics.
        pass


def _utc_now():
    return datetime.now(UTC)


@contextmanager
def serve(
    *,
    clock=_utc_now,
    cache_dir: Path | None = None,
    web_dist: Path | None = None,
    browser_session=False,
    review_dir: Path | None = None,
    write_ops=None,
    project_source=None,
):
    """Bind a fresh IPv4 loopback port only inside the explicit context."""
    if (web_dist is not None or browser_session) and cache_dir is None:
        raise ValueError("Web mode requires a cache directory")
    if review_dir is not None and not browser_session:
        raise ValueError("Reviews require browser sessions")
    if project_source and not (web_dist and browser_session):
        raise ValueError("Project source requires a paired workbench")
    files = load_build(web_dist) if web_dist is not None else {}
    if browser_session:
        files.update(FILES)
    with _listen(
        lambda port: Demo(port, clock, cache_dir),
        files,
        clock,
        review_dir,
        browser_session,
        write_ops,
        project_source,
    ) as demo:
        yield demo


@contextmanager
def serve_status(*, authority: Authority, load_snapshot):
    """Serve status only. The host owns authentication and snapshot acquisition."""
    with _listen(
        lambda port: _Status(port, authority, load_snapshot), {}, None, None, False
    ) as api:
        yield api


@contextmanager
def _listen(factory, files, clock, review_dir, browser_session, write_ops=None, project_source=None):
    with _Server(("127.0.0.1", 0), _Handler) as server:
        server.review_dir = review_dir
        server.clock = clock
        server.files = files
        server.demo = factory(server.server_port)
        server.demo.project_source = project_source
        server.demo.write_ops = write_ops
        server.demo.pairing = Pairing(clock) if browser_session else None
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        try:
            yield server.demo
        finally:
            if server.demo.pairing:
                server.demo.pairing.revoke(close=True)
            server.demo._close()
            server.shutdown()
            thread.join()
