"""Read-only evidence for assignments already authorized by the project read API."""

import hashlib
import json
import re
from collections import defaultdict
from datetime import datetime

from .. import delivery
from ..errors import ConflictError, MadkError, NotFoundError
from ..github_adapter import (
    _canonical_json,
    _extract_json_document,
    _validate_handoff_report,
    _validate_id,
)
from .business import _REPO


def timestamp(event):
    if event.get("recorded_at"):
        stamp = datetime.fromisoformat(event["recorded_at"])
        if stamp.tzinfo is not None:
            return stamp.isoformat()
    return None


def checkpoint(payload):
    sha = payload.get("checkpoint_commit")
    if isinstance(sha, str) and re.fullmatch(r"[0-9a-fA-F]{40}(?:[0-9a-fA-F]{24})?", sha):
        return sha.lower()
    return None


def _pull(repository, url):
    if isinstance(url, str):
        match = re.fullmatch(
            rf"https://github\.com/{re.escape(repository)}/pull/([1-9][0-9]{{0,15}})",
            url,
            re.ASCII | re.IGNORECASE,
        )
        if match and int(match[1]) < 2**53:
            return int(match[1])
    return None


def _digest(report):
    return hashlib.sha256(_canonical_json(report).encode()).hexdigest()


def _report(adapter, task, payload, evidence, handoffs):
    """Read the immutable artifact at the same revision. Never export report text."""
    key = task["assignment_id"]
    handoff = evidence["kind"] == "handoff"
    if handoff:
        identifier = payload.get("handoff_id")
        _validate_id(identifier, "handoff_id")
        evidence["handoff_id"] = identifier
        path = f".madk/handoffs/{identifier}.json"
    else:
        evidence["pull"] = _pull(evidence["repository"], payload.get("pr_url"))
        path = f".madk/deliveries/{key}.json"
    if not evidence["checkpoint"]:
        return "incomplete"
    try:
        file = adapter.client.get_contents(
            adapter.project_repository, path, ref=adapter.project_branch
        )
    except NotFoundError:
        return "missing"
    except (MadkError, OSError):
        return "unavailable"
    report = json.loads(file.content)
    if handoff:
        _validate_handoff_report(report)
        if report["handoff_id"] != identifier:
            return "mismatch"
    else:
        delivery._validate(report, key)
        digest = _digest(report)
        if digest != payload.get("report_sha256") or report["pr_url"] != payload.get("pr_url"):
            return "mismatch"
    if (
        report["assignment_id"] != key
        or report["project_id"] != task["project_id"]
        or any(
            report[k] != payload[k]
            for k in ("issue_ref", "branch", "from_session_id", "checkpoint_commit")
        )
    ):
        return "mismatch"
    evidence["tests"] = len(report["tests_run"])
    evidence["files"] = len(report["changed_files"])
    if handoff:
        handoffs[key] = (task["issue_ref"], identifier, _digest(report))
        evidence["written_at"] = datetime.fromisoformat(report["created_at"]).isoformat()
        evidence["remaining"] = len(report["remaining"])
        evidence["blockers"] = len(report["blockers"])
    return "matched"


def attach_evidence(adapter, config, packets, events, data):
    tasks = {row["assignment_id"]: row for row in data["assignments"]}
    sessions = {row["session_id"]: row for row in data["sessions"]}
    histories = defaultdict(list)
    handoffs = {}
    for event in events:
        kind = event["event_type"]
        payload = event["payload"]
        key = event["aggregate_id"]
        if kind == "session.status_changed":
            sessions[key]["status_at"] = timestamp(event)
            continue
        if kind == "lease.released":
            evidence = tasks[payload["assignment_id"]]["evidence"]
            evidence.update(
                released_at=timestamp(event), released_by=event["actor_id"], release_id=key
            )
            continue
        if event["aggregate_type"] != "assignment":
            continue
        task = tasks[key]
        packet = packets[key]
        history = histories[task["issue_ref"].casefold()]
        if kind == "assignment.created":
            repo = adapter.delivery_repository(packet, config)
            if not _REPO.fullmatch(repo):
                raise ValueError("Invalid delivery repository")
            evidence = task["evidence"] = {
                "repository": repo,
                "created_at": timestamp(event),
            }
            branch = packet["branch"]
            if re.fullmatch(r"[\w./-]{1,255}", branch):
                evidence["branch"] = branch
            if history and history[-1]["event_type"] == "assignment.handed_off":
                previous = tasks[history[-1]["aggregate_id"]]["evidence"]
                try:
                    # Reuse the adapter's same-Issue transfer rules. A second
                    # assignment alone cannot establish the handoff chain.
                    delivery.predecessor(history, event)
                except (ConflictError, TypeError):
                    previous["transfer_conflict"] = True
                else:
                    if previous["report"] == "matched":
                        previous["next"] = key
                        evidence["previous"] = history[-1]["aggregate_id"]
        elif kind == "assignment.started":
            task["evidence"].update(lease_id=payload["lease_id"], started_at=timestamp(event))
            continue
        elif kind in ("assignment.handed_off", "assignment.delivered"):
            evidence = task["evidence"]
            evidence.update(
                kind="handoff" if kind == "assignment.handed_off" else "delivery",
                checkpoint=checkpoint(payload),
                reported_at=timestamp(event),
            )
            try:
                evidence["report"] = _report(adapter, task, payload, evidence, handoffs)
            except (MadkError, ValueError, KeyError, TypeError, RecursionError, OverflowError):
                evidence["report"] = "mismatch"
        history.append(event)
    return handoffs


def _comment(rows, identifier, digest):
    if rows is None:
        return {"comment": "unavailable"}
    if len(rows) >= 100:
        # The first page cannot exclude duplicate or conflicting markers.
        return {"comment": "limited"}
    marker = f"<!-- madk:handoff:{identifier} -->"
    matches = [r for r in rows if marker in r["body"]]
    if not matches:
        return {"comment": "missing"}
    if len(matches) != 1:
        return {"comment": "duplicate"}
    item = matches[0]
    number = item.get("id")
    if type(number) is not int or not 0 < number < 2**53:
        return {"comment": "unavailable"}
    try:
        if _digest(_extract_json_document(item["body"], marker)) == digest:
            return {"comment": "matched", "comment_id": number}
    except (MadkError, ValueError, RecursionError, OverflowError):
        pass
    return {"comment": "mismatch"}


def handoff_comments(client, business, handoffs):
    """Compare full reports in memory. Query only the operator-selected repository."""
    if not business:
        return {}
    repository = business["repository"]
    pages = {}
    results = {}
    for key in reversed(handoffs):
        issue, identifier, digest = handoffs[key]
        repo, number = issue.split("#")
        if repo.casefold() != repository.casefold():
            continue
        if number not in pages:
            if len(pages) >= 3:
                results[key] = {"comment": "skipped"}
                continue
            try:
                rows = client.get_json(
                    f"/repos/{repository}/issues/{number}/comments", params={"per_page": 100}
                )
                if not isinstance(rows, list) or not all(
                    isinstance(r, dict) and isinstance(r.get("body"), str) for r in rows
                ):
                    raise ValueError
                pages[number] = rows
            except (MadkError, OSError, ValueError, RecursionError):
                pages[number] = None
        results[key] = _comment(pages[number], identifier, digest)
    return results
