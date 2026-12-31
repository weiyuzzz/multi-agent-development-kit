"""Read-only review observations for the tool repository."""

import hashlib
import json
import re
from datetime import UTC, datetime, timedelta
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, build_opener

from madk_core.public_progress.github import REPO
from madk_core.public_progress.snapshot import read_snapshot

from .matrix import LEGACY as CELLS
from .matrix import expected
from .matrix import successful as successful


class Incomplete(Exception):
    """Fixed reason code only."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _get(path):
    try:
        with build_opener(NoRedirect).open(
            f"https://api.github.com/repos/{REPO}/{path}", timeout=8
        ) as response:
            raw = response.read(4_000_001)
            if response.status != 200 or len(raw) > 4_000_000:
                raise Incomplete("invalid_response")
            return json.loads(raw), 'rel="next"' in response.headers.get("Link", "")
    except HTTPError as exc:
        exc.close()
        code = "rate_limited" if exc.code in (403, 429) else "http_error"
        raise Incomplete(code) from None
    except (OSError, HTTPException):
        raise Incomplete("network_error") from None


def _number(value):
    if type(value) is not int or not 0 < value < 2**63:
        raise Incomplete("invalid_number")
    return value


def _identity(pr):
    sha = pr["head"]["sha"]
    if not re.fullmatch("[a-f0-9]{40}", sha) or type(pr["draft"]) is not bool:
        raise Incomplete("invalid_pr")
    target = "main" if pr["base"]["ref"] == "main" else "other"
    return _number(pr["number"]), sha, pr["draft"], target, pr["state"]


def _collection(path, key):
    page, more = _get(path + "&per_page=100&page=1")
    rows = page[key]
    if more or not isinstance(rows, list) or len(rows) != page["total_count"] or len(rows) > 100:
        raise Incomplete("incomplete_page")
    return rows


def _matrix(number, sha, cells):
    runs = _collection(f"actions/runs?head_sha={sha}&event=pull_request", "workflow_runs")
    matching = [
        run
        for run in runs
        if run["path"] == ".github/workflows/ci.yml"
        and run["event"] == "pull_request"
        and run["head_sha"] == sha
        and any(pr["number"] == number for pr in run["pull_requests"])
    ]
    if not matching:
        raise Incomplete("missing_run")
    run = max(matching, key=lambda r: _number(r["id"]))
    rid = run["id"]
    jobs = _collection(f"actions/runs/{rid}/jobs?filter=latest", "jobs")
    names = [job["name"] for job in jobs]
    planned = expected(names)
    if not planned:
        raise Incomplete("missing_jobs")
    cells.clear()
    cells.update(dict.fromkeys(planned, "missing"))
    seen = set()
    for job in jobs:
        name = job["name"]
        if (
            name not in cells
            or name in seen
            or job["run_id"] != rid
            or not 1 <= _number(job["run_attempt"]) <= _number(run["run_attempt"])
            or (
                job["run_attempt"] != run["run_attempt"]
                and (
                    planned == CELLS
                    or name.startswith("required (")
                    or job["conclusion"] != "success"
                )
            )
            or job["head_sha"] != sha
        ):
            raise Incomplete("inconsistent_jobs")
        seen.add(name)
        result = job["conclusion"]
        cells[name] = (
            "pending"
            if job["status"] != "completed"
            else result
            if result in ("success", "cancelled", "failure", "skipped", "timed_out")
            else "unknown"
        )
    if seen != set(planned):
        raise Incomplete("missing_jobs")
    age = datetime.now(UTC) - datetime.fromisoformat(run["updated_at"])
    if not timedelta() <= age < timedelta(hours=24):
        raise Incomplete("stale_run")
    if (
        run["status"] != "completed"
        or run["conclusion"] != "success"
        or set(cells.values()) != {"success"}
    ):
        raise Incomplete("ci_not_success")


def _row(number, sha, draft=None, target=None):
    return {
        "pr": number,
        "head": sha,
        "draft": draft,
        "target": target,
        "ci": dict.fromkeys(CELLS, "missing"),
        "green": False,
        "reasons": [],
    }


def _inspect(pr):
    number, sha, draft, target, state = identity = _identity(pr)
    row = _row(number, sha, draft, target)
    reasons = row["reasons"]
    if draft:
        reasons.append("draft")
    if target != "main":
        reasons.append("other_target")
    if state != "open":
        reasons.append("closed")
    try:
        _matrix(number, sha, row["ci"])
    except Incomplete as exc:
        reasons.append(str(exc))
        if str(exc) in ("network_error", "rate_limited", "http_error"):
            return row
    try:
        if _identity(_get(f"pulls/{number}")[0]) != identity:
            reasons.append("pr_drift")
    except Incomplete as exc:
        reasons.append(str(exc))
    row["green"] = not set(reasons) - {"draft"}
    return row


def _pulls(number):
    if number is not None:
        pr = _get(f"pulls/{_number(number)}")[0]
        if pr["number"] != number:
            raise Incomplete("invalid_pr")
        return [pr]
    result = []
    for page in (1, 2):
        rows, more = _get(f"pulls?state=open&sort=created&direction=asc&per_page=5&page={page}")
        if not isinstance(rows, list) or len(rows) > 5 or any(p["state"] != "open" for p in rows):
            raise Incomplete("invalid_page")
        result.extend(rows)
        if not more:
            if len({_number(p["number"]) for p in result}) != len(result):
                raise Incomplete("duplicate_pr")
            return result
    raise Incomplete("page_limit")


def observe(cache_dir=None, *, live=False, number=None):
    if live == (cache_dir is not None) or (number is not None and not live):
        raise ValueError("select cache or explicit live mode")
    report = {
        "schema_version": "1.0",
        "repository": REPO,
        "source": "live" if cache_dir is None else "cache",
        "observed_at": datetime.now(UTC).isoformat(),
        "error": None,
        "items": [],
    }
    try:
        if cache_dir is None:
            for pr in _pulls(number):
                row = _inspect(pr)
                report["items"].append(row)
                for reason in row["reasons"]:
                    if reason in ("rate_limited", "network_error", "http_error", "pr_drift"):
                        raise Incomplete(reason)
        else:
            snapshot = read_snapshot(cache_dir)
            report["observed_at"] = snapshot["observed_at"]
            if snapshot["stale"]:
                report["error"] = "stale_or_missing_cache"
            for pr in snapshot["pull_requests"] or []:
                row = _row(pr["number"], pr["head_sha"])
                row["reasons"] = ["cache_without_ci"]
                report["items"].append(row)
    except Incomplete as exc:
        report["error"] = str(exc)
    except (TypeError, KeyError, ValueError, OverflowError, RecursionError):
        report["error"] = "invalid_response"
    if report["error"]:
        for row in report["items"]:
            row["green"] = False
            if report["error"] not in row["reasons"]:
                row["reasons"].append(report["error"])
    return report


def classify(report, previous):
    current = previous.copy()
    for row in report["items"]:
        key = str(row["pr"])
        digest = hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()
        old = previous.get(key)
        current[key] = {"head": row["head"], "digest": digest}
        row["change"] = (
            "new"
            if not old
            else "updated"
            if old["head"] != row["head"]
            else "duplicate"
            if old == current[key]
            else "status_changed"
        )
    return current


def ready_batch(limit=3, page=1):
    """Inspect a bounded, oldest-first subset. This is never a full observation."""
    if type(limit) is not int or not 1 <= limit <= 3:
        raise ValueError("choose 1 to 3 PRs")
    if type(page) is not int or page < 1:
        raise ValueError("choose a positive page")
    rows, more = _get(
        f"pulls?state=open&base=main&sort=created&direction=asc&per_page=10&page={page}"
    )
    if not isinstance(rows, list) or len(rows) > 100:
        raise Incomplete("invalid_page")
    selected = []
    seen = set()
    inspected = 0
    blockers = []
    for pr in rows:
        if inspected == 10 or len(selected) == limit:
            more = True
            break
        number, _, draft, target, state = _identity(pr)
        if number in seen or target != "main" or state != "open":
            raise Incomplete("invalid_page")
        seen.add(number)
        if draft:
            continue
        inspected += 1
        row = _inspect(pr)
        if row["green"]:
            selected.append({"pr": number, "head": row["head"]})
        elif set(row["reasons"]) <= {"ci_not_success", "missing_run", "missing_jobs", "stale_run"}:
            blockers.append(number)
        else:
            raise Incomplete("incomplete_observation")
    return {"candidates": selected, "skipped": blockers, "partial": more}
