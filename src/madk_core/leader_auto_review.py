"""Leader auto-review channel, phase 1: summarize, never merge.

Polls new delivery/handoff notices through the dispatch-watch cursor, then
for each notice checks the PR head against the delivered checkpoint, folds
CI state at that head, and compares changed files with the assignment
packet scope. Output is a bounded review summary with a merge
recommendation. Merging always stays behind the human confirmation gate:
this module performs no writes.
"""

import json
import re
import sys

from .dispatch_watch import poll_once
from .errors import PolicyViolation
from .leader_status import _ci

_PR_URL = re.compile(
    r"https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/pull/([0-9]+)"
)
_MAX_FILES = 100


def _in_scope(path, scope):
    return any(
        path == entry.rstrip("/") or path.startswith(entry.rstrip("/") + "/")
        for entry in scope
        if isinstance(entry, str) and entry
    )


def recommend(*, ci, head_matches, out_of_scope, pr_state):
    """Pure merge recommendation; human confirmation is always required."""
    reasons = []
    if pr_state != "open":
        reasons.append(f"pr_{pr_state}")
    if not head_matches:
        reasons.append("head_differs_from_checkpoint")
    if ci == "failure":
        reasons.append("ci_failure")
    elif ci == "pending":
        reasons.append("ci_pending")
    elif ci != "success":
        reasons.append("ci_unknown")
    if out_of_scope:
        reasons.append("files_outside_scope")
    if reasons:
        return {"recommendation": "hold", "reasons": reasons,
                "human_confirmation_required": True}
    return {"recommendation": "merge", "reasons": [],
            "human_confirmation_required": True}


def review_notice(client, notice, scope):
    """Build one bounded review summary for a delivery/handoff notice."""
    summary = {
        "assignment_id": notice.get("assignment_id"),
        "issue_ref": notice.get("issue_ref"),
        "worker": notice.get("worker"),
        "event_type": notice.get("event_type"),
        "checkpoint_commit": notice.get("checkpoint_commit"),
    }
    match = _PR_URL.fullmatch(notice.get("pr_url") or "")
    if not match:
        summary.update(recommend(ci="unknown", head_matches=False,
                                 out_of_scope=[], pr_state="missing"))
        summary["reasons"] = ["no_pr_url"] + summary["reasons"]
        return summary
    repo, number = match.group(1), int(match.group(2))
    summary["pr"] = f"{repo}#{number}"
    try:
        pr = client.get_json(f"/repos/{repo}/pulls/{number}")
        head = pr["head"]["sha"]
        files = client.get_json(
            f"/repos/{repo}/pulls/{number}/files",
            params={"per_page": _MAX_FILES},
        )
        paths = [f["filename"] for f in files if isinstance(f, dict)]
    except Exception:  # noqa: BLE001 - bounded summary, never echo remote data
        summary.update(recommend(ci="unknown", head_matches=False,
                                 out_of_scope=[], pr_state="unavailable"))
        return summary
    out_of_scope = [p for p in paths if not _in_scope(p, scope or [])]
    summary.update(
        pr_state=pr.get("state"),
        head=head,
        ci=_ci(client, repo, head),
        changed_files=len(paths),
        files_truncated=len(paths) >= _MAX_FILES,
        out_of_scope_files=out_of_scope[:20],
    )
    summary.update(recommend(
        ci=summary["ci"],
        head_matches=head == notice.get("checkpoint_commit"),
        out_of_scope=out_of_scope,
        pr_state=pr.get("state"),
    ))
    return summary


def auto_review(adapter, credential, args):
    """Poll new notices once and emit review summaries. Read-only."""
    if not credential or adapter.project_branch or adapter.agents_path or adapter.config_path:
        raise PolicyViolation("Auto-review requires an Agent credential and default project paths")
    if not 1 <= getattr(args, "limit", 10) <= 50:
        raise PolicyViolation("Use a limit of 1-50 notifications")
    captured = {}

    def emit(result):
        captured.update(result)

    try:
        poll_once(adapter, credential, args.cache_dir, emit,
                  device=args.device, limit=getattr(args, "limit", 10))
    except Exception:  # noqa: BLE001 - never print remote data or credentials
        raise PolicyViolation(
            "Auto-review poll failed. Check identity, event history and local cursor."
        ) from None
    if captured.get("role") != "leader":
        raise PolicyViolation("Auto-review is Leader-only")
    reviews = []
    for notice in captured.get("notifications", []):
        scope = []
        try:
            packet = adapter.get_assignment_packet(
                notice["issue_ref"], notice["assignment_id"]
            )
            scope = packet.get("scope") or []
        except Exception:  # noqa: BLE001 - scope unknown means hold, not crash
            scope = []
        reviews.append(review_notice(adapter.client, notice, scope))
    print(json.dumps({
        "project_id": captured.get("project_id"),
        "revision": captured.get("revision"),
        "reviews": reviews,
        "truncated": captured.get("truncated", 0),
        "auto_merge": False,
        "prompt": "评审摘要已生成，合并需人工确认。" if reviews else None,
    }, ensure_ascii=not sys.stdout.isatty()), flush=True)
    return 0
