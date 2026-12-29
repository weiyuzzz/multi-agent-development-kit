"""Local operator review. A cache can identify blockers, never prove release."""

import json
from collections import Counter
from datetime import datetime

from .projection import nonempty, utc_time


def _expected(heads):
    expected = {}
    for project, revision, event_id in heads:
        if (
            not nonempty(project)
            or project == "_global"
            or project in expected
            or type(revision) is not int
            or not 0 < revision < 2**63
            or not nonempty(event_id)
        ):
            raise ValueError("Expected unique projects, positive revisions and event IDs")
        expected[project] = (revision, event_id)
    if not expected:
        raise ValueError("Supply the complete list of project heads")
    return expected


def _sync_issues(source, expected, anchor, now):
    if expected is None:
        yield "unlisted"
    if source is None:
        yield "unseen"
        return
    if source["status"] != "current":
        yield source["status"]
    if not source["last_synced_at"]:
        yield "missing_time"
    else:
        age = (now - datetime.fromisoformat(source["last_synced_at"])).total_seconds()
        if age < 0:
            yield "future"
        elif age > 900:
            yield "stale"
    if expected is not None:
        revision, event_id = expected
        if revision != source["head_revision"] or revision != source["cursor"]:
            yield "revision_mismatch"
        elif anchor != event_id:
            yield "anchor_mismatch"


def report(db, usage, account, heads, generated_at):
    """Caller holds RegistrySync's writer lock across both projection reads."""
    if not nonempty(account):
        raise ValueError("Account required")
    expected = _expected(heads)
    stamp = utc_time(generated_at)
    now = datetime.fromisoformat(stamp)
    index = usage.report(generated_at=stamp)
    projects = {p["project_id"]: p for p in index["projects"]}
    pending = {f["project_id"] for f in index["findings"] if f["code"] == "assignment_review"}
    flagged = {f["project_id"] for f in index["findings"] if f["code"] != "assignment_review"}
    rejected = {
        row[0] for row in db.execute("SELECT DISTINCT project_id FROM jobs WHERE state='rejected'")
    }
    # A removed member can still hold a lease. Do not use the member-filtered view.
    held = Counter(
        row["project_id"] for row in index["usage"]["active_usage"] if row["account_id"] == account
    )
    rows = []
    for project in sorted(expected.keys() | projects.keys() | rejected):
        source = projects.get(project)
        cursor = source["cursor"] if source else 0
        tip = db.execute(
            "SELECT body FROM applied_events WHERE project_id=? AND revision=?",
            (project, cursor),
        ).fetchone()
        anchor = json.loads(tip[0]).get("event_id") if tip else None
        reasons = list(_sync_issues(source, expected.get(project), anchor, now))
        if project in rejected:
            reasons.append("rejected_input")
        if project in pending:
            reasons.append("assignment_review")
        if project in flagged:
            reasons.append("index_finding")
        if held[project]:
            reasons.append("lease_held")
        rows.append(
            {
                "project_id": project,
                "cursor": cursor,
                "last_synced_at": source["last_synced_at"] if source else None,
                "known_held": held[project],
                "reasons": reasons,
            }
        )
    return {
        "schema_version": "1.0",
        "generated_at": stamp,
        "advisory_only": True,
        "status": "blocked" if any(row["reasons"] for row in rows) else "review_required",
        "projects": rows,
    }
