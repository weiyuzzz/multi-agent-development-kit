"""Read-only, bounded Leader projection of GitHub adapter evidence."""

import json
import re
from collections import Counter
from datetime import UTC, datetime

from .historical import cancelled
from .decisions import check_lease_sources, verify_handoff_release
from .errors import MadkError, PolicyViolation
from .github_adapter import GitHubProjectAdapter, _validate_id
from .global_registry import GlobalRegistry
from .issue_ref import validate_issue_ref
from .overview.heartbeat import observation
from .quota_scheduling import suggest_schedule
from .registry_sync.projection import quota_view, utc_time

_SHA = re.compile("[0-9a-f]{40}")
_REMOTE_ERRORS = (
    MadkError,
    OSError,
    OverflowError,
    ValueError,
    KeyError,
    TypeError,
    AttributeError,
)
MAX_BYTES = 32768


def _require(condition):
    if not condition:
        raise PolicyViolation("Inconsistent status evidence")


def _ci(client, repo, sha):
    """Fold latest Checks and legacy commit statuses at exactly the displayed head."""
    base = f"/repos/{repo}/commits/{sha}"
    try:
        checks = client.get_json(base + "/check-runs", params={"filter": "latest", "per_page": 100})
        statuses = client.get_json(base + "/status", params={"per_page": 100})
        runs = checks["check_runs"]
        _require(isinstance(runs, list) and checks["total_count"] == len(runs))
        _require(statuses["sha"] == sha and type(statuses["total_count"]) is int)
        states = []
        if statuses["total_count"]:
            states.append(statuses["state"])
        for run in runs:
            _require(run["head_sha"] == sha)
            if run["status"] != "completed":
                states.append("pending")
            elif run["conclusion"] in (
                "failure",
                "cancelled",
                "timed_out",
                "action_required",
                "startup_failure",
                "stale",
            ):
                states.append("failure")
            elif run["conclusion"] not in ("skipped", "neutral"):
                states.append(run["conclusion"])
        if "failure" in states or "error" in states:
            return "failure"
        if "pending" in states:
            return "pending"
        if states and all(s == "success" for s in states):
            return "success"
    except _REMOTE_ERRORS:
        pass
    return "unknown"


def _pulls(client, repos, limit):
    rows = []
    unavailable = []
    scanned = 0
    more = False
    for repo in repos[:10]:
        remaining = limit - len(rows)
        if not remaining:
            break
        scanned += 1
        try:
            pulls = client.get_json(
                f"/repos/{repo}/pulls",
                params={
                    "state": "open",
                    "sort": "updated",
                    "direction": "desc",
                    "per_page": remaining + 1,
                },
            )
            _require(isinstance(pulls, list))
            batch = []
            for pr in pulls[:remaining]:
                number, sha = pr["number"], pr["head"]["sha"]
                _require(pr["state"] == "open" and type(number) is int and 0 < number < 10**16)
                _require(_SHA.fullmatch(sha))
                batch.append({"pr": f"{repo}#{number}", "head": sha, "ci": _ci(client, repo, sha)})
            rows.extend(batch)
            more |= len(pulls) > remaining
        except _REMOTE_ERRORS:
            unavailable.append(repo)
    return {
        "items": rows,
        "truncated": more or scanned < len(repos),
        "unavailable": unavailable,
        "unscanned": len(repos) - scanned,
    }


def _bounded(rows, limit):
    return {"items": rows[:limit], "omitted": max(0, len(rows) - limit)}


def _open_work(client, repos, limit):
    """GitHub's Issues collection includes PRs. Never count the bounded PR preview."""
    remaining = 10
    counts = {"issues": 0, "prs": 0}
    blocked = []
    unavailable = []
    scanned = 0
    for repo in repos:
        if not remaining:
            break
        scanned += 1
        seen = set()
        try:
            page = 0
            while remaining:
                remaining -= 1
                page += 1
                rows = client.get_json(
                    f"/repos/{repo}/issues",
                    params={"state": "open", "per_page": 100, "page": page},
                )
                _require(isinstance(rows, list) and len(rows) <= 100)
                for row in rows:
                    n = row["number"]
                    _require(type(n) is int and 0 < n < 10**16 and n not in seen)
                    _require(row["state"] == "open")
                    seen.add(n)
                    if "pull_request" in row:
                        _require(isinstance(row["pull_request"], dict))
                        counts["prs"] += 1
                        continue
                    counts["issues"] += 1
                    labels = row["labels"]
                    _require(isinstance(labels, list))
                    if any(label["name"] == "stage:blocked" for label in labels):
                        blocked.append(f"{repo}#{n}")
                if len(rows) < 100:
                    break
            else:
                unavailable.append(repo)
        except _REMOTE_ERRORS:
            unavailable.append(repo)
    incomplete = bool(unavailable or scanned < len(repos))
    return {
        "open_counts": {
            **({"issues": None, "prs": None} if incomplete else counts),
            "unavailable": unavailable,
            "unscanned": len(repos) - scanned,
        },
        "blockers": {**_bounded(blocked, limit), "incomplete": incomplete},
    }


def _ownership(events, project, leader, registry, limit):
    check_lease_sources(events)
    terminal = cancelled(events)
    tasks = {}
    reviews = {}
    deliveries = {}
    handoffs = {}
    seen = set()
    for event in events:
        _require(event["project_id"] == project and event["event_id"] not in seen)
        seen.add(event["event_id"])
        kind, key, payload = event["event_type"], event["aggregate_id"], event["payload"]
        if kind.startswith("assignment."):
            _require(event["aggregate_type"] == "assignment")
        if kind == "assignment.created":
            worker = payload["preferred_worker_agent_id"]
            _validate_id(worker, "worker")
            _validate_id(key, "assignment")
            mode = payload["assignment_type"]
            issue = validate_issue_ref(payload["issue_ref"])
            _require(key not in tasks and mode in ("active", "reserved") and len(issue) <= 180)
            tasks[key] = {"worker": worker, "assignment": key, "issue": issue, "state": mode}
        elif kind in ("assignment.delivered", "assignment.handed_off"):
            task = tasks[key]
            _require(task["worker"] == event["actor_id"] and task["issue"] == payload["issue_ref"])
            _require(key not in reviews and _SHA.fullmatch(payload["checkpoint_commit"]))
            _validate_id(payload["from_session_id"], "session")
            task["state"] = kind.split(".")[1]
            reviews[key] = {
                **task,
                "checkpoint": payload["checkpoint_commit"],
                "session": payload["from_session_id"],
            }
            if kind == "assignment.delivered":
                _require(payload["assignment_id"] == key)
                deliveries[key] = payload
            else:
                handoffs[key] = event
        elif kind == "lease.released":
            assignment = payload["assignment_id"]
            task = tasks[assignment]
            if assignment in terminal:
                _require(task["state"] == "handed_off")
                task["state"] = "cancelled"
                reviews.pop(assignment)
                continue
            _require(event["aggregate_type"] == "execution_lease" and event["actor_id"] == leader)
            if task["state"] == "delivered":
                _require(
                    key == "delivery-" + assignment
                    and payload
                    == {
                        **deliveries[assignment],
                        "reason": "pr_created",
                        "stopped_session": reviews[assignment]["session"],
                    }
                )
            elif task["state"] == "handed_off":
                verify_handoff_release(event, handoffs[assignment], leader)
            else:
                _require(False)
            task["state"] = "released"
            reviews.pop(assignment, None)
        elif kind in (
            "assignment.started",
            "assignment.reserved",
            "assignment.cancelled",
            "assignment.completed",
        ):
            _require(tasks[key]["state"] != "handed_off")
            tasks[key]["state"] = "active" if kind == "assignment.started" else kind.split(".")[1]
            reviews.pop(key, None)

    workers = {
        a["agent_id"]: {"worker": a["agent_id"], "registration": a["status"], "counts": Counter()}
        for a in registry["agents"]
        if a["agent_id"] != leader
    }
    for task in reversed(tasks.values()):
        if task["state"] in ("released", "cancelled", "completed"):
            continue
        worker = task["worker"]
        row = workers.setdefault(
            worker, {"worker": worker, "registration": "unknown", "counts": Counter()}
        )
        row["counts"][task["state"]] += 1
        if "latest" not in row or (
            task["state"] == "active" and row["latest"]["state"] != "active"
        ):
            row["latest"] = {k: task[k] for k in ("state", "assignment", "issue")}
    rows = sorted(workers.values(), key=lambda r: (not bool(r["counts"]), r["worker"]))
    recent = []
    for e in reversed(events[-limit:]):
        row = {
            k: e[k] for k in ("event_id", "event_type", "aggregate_id", "actor_id", "recorded_at")
        }
        for value in row.values():
            _require(isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_.:+-]{1,128}", value))
        recent.append(row)
    return {
        "workers": _bounded(rows, limit),
        "awaiting_review": _bounded(list(reversed(reviews.values())), limit),
        "recent_events": {"items": recent, "omitted": len(events) - len(recent)},
    }


def _quota_hint(reading, now):
    if not reading or reading["state"] != "known":
        return {"state": reading["state"] if reading else "unknown", "hint": "verify"}
    reset = reading.get("reset_at")
    state = "known"
    if reading["observed_at"] > now:
        state = "conflict"
    elif reset is None:
        state = "unverified"
    elif now >= reset:
        state = "expired"
    if state != "known":
        return {"state": state, "hint": "verify"}
    return {
        "state": state,
        "remaining_percent": reading["value"],
        "observed_at": reading["observed_at"],
        "reset_at": reset,
        "confidence": reading["confidence"],
        "hint": "pause" if reading["value"] <= 15 else "none",
    }


def _attach_quota(workers, agents, root):
    # Only join visible project members. Never print free text or cross-project IDs.
    accounts = {a["agent_id"]: a["account_id"] for a in agents}
    visible = {accounts[w["worker"]] for w in workers if w["worker"] in accounts}
    observations = GlobalRegistry(root).read("quota")
    readings = {
        row["account_id"]: row
        for row in quota_view(observations.values(), visible)
        if row["unit"] == "percent"
    }
    now = utc_time(datetime.now(UTC).isoformat())
    for worker in workers:
        account = accounts.get(worker["worker"])
        worker["quota"] = _quota_hint(readings.get(account), now)


def _attach_quota_snapshot(workers, agents, directory):
    from .quota_sync import read_quota_summaries

    accounts = {a["agent_id"]: a["account_id"] for a in agents}
    summaries = read_quota_summaries(directory)
    for worker in workers:
        summary = summaries.get(accounts.get(worker["worker"]))
        if summary is None:
            worker["quota"] = {"state": "unknown", "hint": "verify"}
        elif summary["state"] == "known":
            worker["quota"] = {
                "state": "known",
                "remaining_percent": summary["remaining_percent"],
                "observed_at": summary["observed_at"],
                "reset_at": summary["reset_at"],
                "confidence": summary["confidence"],
                "hint": summary["hint"],
            }
        else:
            worker["quota"] = {"state": summary["state"], "hint": "verify"}


def leader_status(
    adapter,
    credential,
    limit=5,
    device=None,
    global_registry=None,
    quota_snapshot=None,
    *,
    heartbeat_dir=None,
):
    """Return one JSON line. Never include upstream exceptions, bodies or repository content."""
    if not 1 <= limit <= 10:
        raise PolicyViolation("Use --limit 1 through 10")
    if not credential or adapter.project_branch or adapter.agents_path or adapter.config_path:
        raise PolicyViolation(
            "Leader status requires an Agent credential and default project paths"
        )
    try:
        client, repo = adapter.client, adapter.project_repository
        revision = client.get_json(f"/repos/{repo}/commits/HEAD")["sha"]
        _require(_SHA.fullmatch(revision))
        pinned = GitHubProjectAdapter(client, repo, project_branch=revision)
        identity = pinned.check_identity(credential, device)
        _require(identity["is_leader"])
        project = identity["project_id"]
        _validate_id(project, "project")
        config = pinned.load_project_config()
        repos = [item["full_name"] for item in config["repositories"]]
        _require(
            all(
                re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,49}/[a-zA-Z0-9_.-]{1,100}", r)
                and r.split("/")[1] not in (".", "..")
                for r in repos
            )
        )
        registry = pinned.load_agents_registry()
        events = pinned.read_events()
        result = _ownership(
            events,
            project,
            identity["agent_id"],
            registry,
            max(limit, len(events) + len(registry["agents"])),
        )
        if quota_snapshot is not None:
            _attach_quota_snapshot(result["workers"]["items"], registry["agents"], quota_snapshot)
        elif global_registry is not None:
            _attach_quota(result["workers"]["items"], registry["agents"], global_registry)
        repos = list({r.casefold(): r for r in repos}.values())
        result.update(_open_work(client, repos, limit))
        result["open_prs"] = _pulls(client, repos, limit)
        now = datetime.now(UTC)
        for row in result["workers"]["items"]:
            beat = None
            if heartbeat_dir is not None:
                beat = observation(heartbeat_dir, project, row["worker"], now)
            row["heartbeat"] = beat or {
                "availability": "unknown",
                "freshness": "unknown",
                "heartbeat_observed_at": None,
            }
        if quota_snapshot is not None or global_registry is not None:
            scheduling = suggest_schedule(result["workers"]["items"], accounts={
                a["agent_id"]: a["account_id"] for a in registry["agents"]
            })
            scheduling["truncated"] = len(result["workers"]["items"]) > limit
            for group in ("available", "pause", "verify", "busy", "unavailable", "reassign"):
                scheduling[group] = scheduling[group][:limit]
            result["scheduling"] = scheduling
        quota_source = "unavailable"
        if quota_snapshot is not None:
            quota_source = "synced_snapshot"
        elif global_registry is not None:
            quota_source = "registry_snapshot"
        if "outcome_control" in config.get("policies", {}):
            from .decisions import recommend
            result["outcomes"] = recommend(config, events, registry, result["workers"]["items"])
        for key in ("workers", "awaiting_review", "recent_events"):
            result[key] = _bounded(result[key]["items"], limit)
        result.update(
            observed_at=now.isoformat(),
            sources={
                "assignments": "project_revision_snapshot",
                "open_counts": "github_live_read",
                "open_prs": "github_live_read",
                "blockers": "github_live_stage_blocked",
                "heartbeat": "synced_snapshot" if heartbeat_dir is not None else "unavailable",
                "quota": quota_source,
            },
            project=project,
            revision=revision,
            execution_authorized=False,
        )
        _require(adapter.check_identity(credential, device) == identity)
        line = json.dumps(result, separators=(",", ":"))
        _require(len(line) + 1 <= MAX_BYTES)
        return line
    except _REMOTE_ERRORS:
        raise PolicyViolation(
            "Leader status unavailable. Check Leader identity and project evidence."
        ) from None
