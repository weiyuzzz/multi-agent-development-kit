"""Optional single-process private identity service. Optional project metadata, no Worker control."""

import hashlib
import hmac
import secrets
import time
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from urllib.parse import urlsplit

from flask import Flask, abort, g, jsonify, redirect, request, send_from_directory

from .access import effective_scope, install_access, resolve
from .accounts import install_accounts
from .audit import AccessLog, install_audit
from .intake import install_intake
from .oidc import Flow, https_url
from .registry import Registry, install_registry
from .usage import install_usage

SESSION = "__Host-madk-web"
PENDING = "__Host-madk-login"
IDLE, ABSOLUTE, WINDOW = 900, 28800, 300
COOKIE = {"secure": True, "httponly": True, "samesite": "Lax", "path": "/"}


@dataclass
class Identity:
    name: str
    subject: str
    actor: str | None
    revision: str | None
    issued: float
    seen: float


def _digest(value):
    return hashlib.sha256(value.encode()).digest()


def create_app(
    origin,
    provider,
    accounts,
    dist: Path,
    clock=time.monotonic,
    *,
    policy=None,
    journal=None,
    github_reader=None,
):
    """Run behind a private HTTPS proxy preserving Host. Never trust identity headers."""
    url = urlsplit(https_url(origin))
    if (
        origin != "https://" + url.netloc
        or not (url.hostname == "localhost" or url.hostname.endswith(".ts.net"))
        or not accounts
        or not isinstance(accounts, dict)
        or not all(isinstance(v, str) and v.strip() for pair in accounts.items() for v in pair)
        or len(set(accounts.values())) != len(accounts)
    ):
        raise ValueError("Expected private origin and unique account mapping")
    accounts = accounts.copy()
    callback = origin + "/auth/callback"
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 1024
    lock = RLock()
    csrf_key = secrets.token_bytes(32)
    pending = {}
    sessions = {}
    log = AccessLog(journal.directory) if journal is not None else None
    attempts = deque()

    def cookie(name):
        values = request.cookies.getlist(name)
        if len(values) > 1:
            abort(400)
        return _digest(values[0] if values else "")

    def csrf(key):
        return hmac.digest(csrf_key, key, "sha256").hex()

    def expire(now):
        for key, item in list(sessions.items()):
            if now < item.seen or now - item.seen >= IDLE or now - item.issued >= ABSOLUTE:
                del sessions[key]
        for key, (started, _) in list(pending.items()):
            if not 0 <= now - started < WINDOW:
                del pending[key]
        while attempts and attempts[0] <= now - 60:
            attempts.popleft()

    @app.before_request
    def boundary():
        if request.headers.get("Host") != url.netloc:
            abort(400)
        if request.method == "POST" and (
            request.headers.get("Origin") != origin
            or request.content_type != "application/json"
            or request.args
            or (
                request.endpoint
                not in ("accounts_api", "catalogue", "github_import", "access_log", "intake")
                and request.get_data() != b"{}"
            )
        ):
            abort(403)

    @app.after_request
    def protect(response):
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'",
            }
        )
        return response

    @app.get("/")
    def root():
        return redirect("/login")

    @app.get("/login")
    def index():
        return send_from_directory(dist, "index.html")

    @app.get("/assets/<filename>")
    def assets(filename):
        return send_from_directory(dist / "assets", filename)

    @app.post("/auth/login")
    def login():
        with lock:
            now = clock()
            expire(now)
            if len(attempts) >= 12:
                return jsonify(error="limited"), 429, {"Retry-After": "60"}
            attempts.append(now)
            if cookie(SESSION) in sessions:
                abort(409)
            pending.pop(cookie(PENDING), None)
            token = secrets.token_urlsafe(32)
            flow = Flow()
            pending[_digest(token)] = (now, flow)
        response = jsonify(location=provider.start(callback, flow))
        response.set_cookie(PENDING, token, max_age=WINDOW, **COOKIE)
        return response

    @app.get("/auth/callback")
    def finish():
        with lock:
            expire(clock())
            browser = cookie(PENDING)
            record = pending.get(browser)
        failure = redirect("/login?failed=1", 303)
        failure.delete_cookie(PENDING, **COOKIE)
        args = request.args
        if (
            not record
            or record[1] is None
            or not set(args) <= {"state", "code", "iss", "session_state"}
            or any(len(args.getlist(k)) != 1 for k in args)
            or not args.get("code")
            or args.get("iss", provider.issuer) != provider.issuer
            or not secrets.compare_digest(args.get("state", "").encode(), record[1].state.encode())
        ):
            return failure
        with lock:
            if pending.get(browser) is not record:
                return failure
            # Retain a cancellable marker while waiting for the identity provider.
            marker = (record[0], None)
            pending[browser] = marker
        try:
            subject = provider.identify(callback, record[1], args["code"])
            name = accounts[subject]
        except Exception:  # noqa: BLE001 - redact all provider failures at the HTTP boundary
            # Provider exceptions can include the authorization code or identity.
            return failure
        with lock:
            now = clock()
            expire(now)
            if pending.pop(browser, None) is not marker or not 0 <= now - record[0] < WINDOW:
                return failure
            sessions.pop(cookie(SESSION), None)
            token = secrets.token_urlsafe(32)
            grant = resolve(policy, subject)
            if grant and log and log.blocked(grant.actor):
                log.record(grant.actor, "blocked_login", 403)
                return failure
            sessions[_digest(token)] = Identity(
                name,
                subject,
                grant.actor if grant else None,
                grant.revision if grant else None,
                now,
                now,
            )
        response = redirect("/login", 303)
        response.delete_cookie(PENDING, **COOKIE)
        response.set_cookie(SESSION, token, max_age=ABSOLUTE, **COOKIE)
        return response

    @contextmanager
    def authorize(*, admin=False):
        # Keep the decision and bounded local operation serialized with logout.
        with lock:
            now = clock()
            expire(now)
            key = cookie(SESSION)
            item = sessions.get(key)
            if not item:
                abort(401)
            # A second tab can replace the shared cookie after logout and login.
            # Reject only the stale page, leaving the new session untouched.
            if (
                request.endpoint == "access"
                and "X-MADK-CSRF" in request.headers
                and not secrets.compare_digest(
                    request.headers["X-MADK-CSRF"].encode(), csrf(key).encode()
                )
            ):
                abort(401)
            g.actor = item.actor
            grant = resolve(policy, item.subject)
            if item.revision is None:
                abort(403)
            if not grant or grant.revision != item.revision or (log and log.blocked(grant.actor)):
                g.reason = "authorization_changed"
                sessions.pop(key, None)
                abort(403)
            if request.args or (admin and grant.role != "admin"):
                abort(403)
            if request.method == "POST" and not secrets.compare_digest(
                request.headers.get("X-MADK-CSRF", "").encode(), csrf(key).encode()
            ):
                abort(403)
            yield effective_scope(grant, registry)

    registry = Registry(journal.directory) if journal is not None else None
    install_access(app, authorize, journal is not None)
    if journal is not None:
        install_audit(app, authorize, log, sessions)
        install_accounts(app, authorize, journal, registry)
        install_registry(app, authorize, registry, github_reader)
        if github_reader is not None:
            from .github_app import install_reader

            install_reader(app, authorize, registry, github_reader)
        install_intake(app, authorize, registry, journal.directory)
        install_usage(app, authorize, journal.directory / "sync")

    @app.get("/auth/session")
    def session():
        with lock:
            now = clock()
            expire(now)
            key = cookie(SESSION)
            item = sessions.get(key)
            if not item:
                return jsonify(authenticated=False), 401
            item.seen = now
            return jsonify(
                authenticated=True,
                name=item.name,
                csrf=csrf(key),
                expiresIn=min(IDLE, ABSOLUTE - (now - item.issued)),
            )

    @app.post("/auth/logout")
    def logout():
        with lock:
            key = cookie(SESSION)
            if key in sessions and not secrets.compare_digest(
                request.headers.get("X-MADK-CSRF", "").encode(), csrf(key).encode()
            ):
                abort(403)
            sessions.pop(key, None)
            pending.pop(cookie(PENDING), None)
        response = jsonify(authenticated=False)
        for name in (SESSION, PENDING):
            response.delete_cookie(name, **COOKIE)
        return response

    return app
