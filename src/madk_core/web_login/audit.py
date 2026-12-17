"""Single-process pilot access decisions. Only store server-owned labels and actor IDs."""

import json
import sqlite3
from contextlib import closing

from flask import abort, g, jsonify, request

from .access import identifier, unique_keys


class AccessLog:
    def __init__(self, directory):
        directory.mkdir(exist_ok=True, parents=True)
        self.path = directory / "access.sqlite3"
        with closing(self.connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS decisions (
                  id INTEGER PRIMARY KEY, time TEXT DEFAULT CURRENT_TIMESTAMP,
                  actor TEXT, operation TEXT NOT NULL, status INTEGER NOT NULL, target TEXT
                );
                CREATE INDEX IF NOT EXISTS by_target ON decisions(target, id);
            """)

    def connect(self):
        if self.path.is_symlink():
            raise sqlite3.OperationalError
        db = sqlite3.connect(self.path, timeout=2)
        db.row_factory = sqlite3.Row
        return db

    def blocked(self, actor):
        with closing(self.connect()) as db:
            row = db.execute(
                "SELECT operation FROM decisions WHERE target=? ORDER BY id DESC LIMIT 1", (actor,)
            ).fetchone()
            return row is not None and row[0] == "revoke"

    def record(self, actor, operation, status, target=None):
        with closing(self.connect()) as db, db:
            return db.execute(
                "INSERT INTO decisions(actor,operation,status,target) VALUES (?,?,?,?)",
                (actor, operation, status, target),
            ).lastrowid

    def revoked(self):
        # The latest decision may be older than the displayed audit window.
        with closing(self.connect()) as db:
            return {
                row["target"]
                for row in db.execute("""
                    SELECT target FROM decisions WHERE operation='revoke' AND id IN (
                        SELECT MAX(id) FROM decisions WHERE target IS NOT NULL GROUP BY target
                    )
                """)
            }

    def recent(self):
        with closing(self.connect()) as db:
            return [
                dict(row)
                for row in db.execute("SELECT * FROM decisions ORDER BY id DESC LIMIT 100")
            ]


def install_audit(app, authorize, log, sessions):
    @app.errorhandler(sqlite3.Error)
    def unavailable(_):
        return jsonify(error="unavailable"), 503

    @app.after_request
    def decision(response):
        if (
            request.path.startswith("/api/")
            and (response.status_code >= 400 or request.method == "POST")
            and not g.get("logged")
        ):
            try:
                log.record(
                    g.get("actor"),
                    g.get("reason", request.endpoint or "unknown"),
                    response.status_code,
                )
            except sqlite3.Error:
                return app.make_response((jsonify(error="unavailable"), 503))
        return response

    @app.route("/api/access-log", methods=["GET", "POST"])
    def access_log():
        with authorize(admin=True) as grant:
            if request.method != "POST":
                revoked = log.revoked()
                return jsonify(
                    records=log.recent(),
                    targets=[{"actor": a, "revoked": a in revoked} for a in grant.targets],
                )
            try:
                c = json.loads(request.get_data(), object_pairs_hook=unique_keys)
                if (
                    not isinstance(c, dict)
                    or set(c) != {"action", "target"}
                    or c["action"] not in ("revoke", "restore")
                    or not identifier(c["target"])
                ):
                    abort(400)
            except (ValueError, RecursionError):
                abort(400)
            target = c["target"]
            if target not in grant.targets:
                abort(403)
            if log.blocked(target) == (c["action"] == "revoke"):
                abort(409)
            event = log.record(grant.actor, c["action"], 200, target)
            g.logged = True
            for key, item in list(sessions.items()):
                if item.actor == target:
                    del sessions[key]
            return jsonify(event=event)
