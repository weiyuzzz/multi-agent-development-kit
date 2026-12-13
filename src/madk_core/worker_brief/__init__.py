"""Produce a verification request only for one freshly observed notice."""

import json
import re
from datetime import UTC, datetime, timedelta
from time import monotonic
from urllib.request import build_opener

from madk_core.assignment_inbox import LEADER_ID, MAX_BYTES, PAGE_SIZE, InboxError
from madk_core.assignment_inbox.team import ACCOUNTS, inspect_team
from madk_core.review_inbox import REPO, NoRedirect
from madk_core.worker_triage import URL, triage, valid_scope

REQUIREMENT = "仅核对。请回读原派单和最新回执，确认身份、版本、授权与执行位。不得据此接单或启动。"


def _page(issue, page, deadline):
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise InboxError("timeout")
    url = f"https://api.github.com/repos/{REPO}/issues/{issue}/comments"
    with build_opener(NoRedirect).open(
        f"{url}?per_page={PAGE_SIZE}&page={page}", timeout=min(8, remaining)
    ) as response:
        raw = response.read(MAX_BYTES + 1)
        if (
            response.status != 200
            or len(raw) > MAX_BYTES
            or monotonic() >= deadline
            or response.headers.get("Content-Length") not in (None, str(len(raw)))
        ):
            raise InboxError("incomplete_page")
        return json.loads(raw), response.headers.get("Link")


def _blocked(reason):
    return {"schema_version": 1, "execution_authorized": False, "reason": reason}


def brief(directory, account, issue, identifier, *, worker_id=None, live=False):
    if (
        not valid_scope(account, issue, worker_id)
        or type(identifier) is not int
        or not 0 < identifier < 2**63
    ):
        return _blocked("账号、Worker、Issue 或评论范围不符")
    if not live:
        return _blocked("离线无法核对当前派单与回执")
    comments = []

    def capture(page, deadline):
        rows, link = _page(issue, page, deadline)
        if isinstance(rows, list):
            comments.extend(rows)
        return rows, link

    selector = {"account": account, "issue": issue, "worker_id": worker_id}
    refreshed = inspect_team(directory, **selector, live=True, reader=capture)
    if refreshed["status"] != "refreshed" or refreshed["error_code"]:
        return _blocked("完整扫描失败或身份不明")
    snapshot = triage(directory, **selector)
    result = evaluate_snapshot(snapshot, comments, account, issue, identifier, worker_id)
    if "brief" in result and triage(directory, **selector) != snapshot:
        return _blocked("缓存已换代，请重新核对")
    return result


def evaluate_snapshot(snapshot, comments, account, issue, identifier, worker_id):
    """Apply the single-notice checks to an already validated complete scan."""
    link = f"{URL}/{issue}#issuecomment-{identifier}"
    items = [item for item in snapshot["items"] if item["url"] == link]
    raw = [row for row in comments if row["id"] == identifier]
    if snapshot["source"] != "cache" or len(items) != 1 or len(raw) != 1:
        return _blocked("未找到唯一可见派单")
    item, row = items[0], raw[0]
    state = item["state"]
    if item["stage"] == "reserved" and state == "unknown":
        return _blocked("预留且历史不明")
    if state != "candidate":
        return _blocked(
            {"reserved": "仍为预留", "superseded": "派单已替代"}.get(state, "派单历史不明")
        )
    task, version = item["task_id"], item["updated_at"]
    if (
        not re.fullmatch(rf"MADK-{issue}-R[1-9][0-9]*(?:-F[1-9][0-9]*)?", task)
        or row["updated_at"] != version
        or (row.get("user") or {}).get("id") != LEADER_ID
        or (row.get("user") or {}).get("login") != "weiyuzzz"
        or not row["body"].startswith(f"### Leader 派单 · {task} · 首项执行 · ")
    ):
        return _blocked("派单版本或身份不符")
    try:
        age = datetime.now(UTC) - datetime.fromisoformat(version)
    except (ValueError, TypeError, OverflowError):
        return _blocked("时间不明")
    if not timedelta() <= age < timedelta(hours=24):
        return _blocked("评论版本过期或时间异常")
    reference = re.compile(rf"(?<![A-Za-z0-9_-]){re.escape(task)}(?![A-Za-z0-9_])")
    superseded = {
        old["url"]: old["updated_at"]
        for old in snapshot["items"]
        if old["task_id"] == task and old["state"] == "superseded" and old["stage"] == "reserved"
    }
    for other in comments:
        if other["id"] == identifier or not reference.search(other["body"]):
            continue
        # The paired reservation repeats the group order in its body.
        author = other.get("user") or {}
        if (
            author.get("id") == LEADER_ID
            and author.get("login") == "weiyuzzz"
            and other["body"].startswith("### Leader 派单 · ")
            and (
                not reference.search(other["body"].splitlines()[0])
                or (
                    other["body"].startswith(f"### Leader 派单 · {task} · Reserved 预留 · ")
                    and superseded.get(f"{URL}/{issue}#issuecomment-{other['id']}")
                    == other["updated_at"]
                )
            )
        ):
            continue
        return _blocked("存在同任务回执或关联评论，请人工核对")
    return {
        "schema_version": 1,
        "execution_authorized": False,
        "brief": {
            "repository": REPO,
            "worker": worker_id or ACCOUNTS[account],
            "issue": issue,
            "task": task,
            "url": link,
            "version": version,
            "requirement": REQUIREMENT,
        },
    }
