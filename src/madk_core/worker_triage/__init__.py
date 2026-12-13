"""Read-only, scoped task list from a single team inbox refresh."""

import os

from madk_core.assignment_inbox.identity import CLOUD, MAC, SHARED
from madk_core.assignment_inbox.team import ACCOUNTS, ISSUES, inspect_team
from madk_core.worker_precheck import precheck

from .receipts import receipt_label

WARNING = "历史通知可能已交付，领取前请核对最新回执及执行权。"
LABELS = {
    "candidate": "首项待核",
    "reserved": "预留",
    "superseded": "已被替代",
    "unknown": "历史未知",
}
URL = "https://github.com/weiyuzzz/multi-agent-development-kit/issues"


def valid_scope(account, issue, worker_id):
    if type(issue) is not int:
        return False
    if account == SHARED:
        return (worker_id, issue) in ((MAC, 52), (CLOUD, 53))
    return account in ACCOUNTS and issue in ISSUES and worker_id is None


def _state(item, result):
    if result["notification_version"] != item["updated_at"]:
        return "unknown"
    history = result["history_status"]
    if history == "superseded":
        return "superseded"
    if history not in ("single", "replacement"):
        return "unknown"
    if item["stage"] == "reserved" and result["status"] == "blocked":
        return "reserved"
    if item["stage"] == "candidate" and result["status"] == "manual_check":
        return "candidate"
    return "unknown"


def triage(directory, account, issue, *, worker_id=None, live=False, include_receipts=None):
    if not valid_scope(account, issue, worker_id):
        raise ValueError("请核对账号、Worker 和 Issue 的对应关系。")
    result = {
        "schema_version": "1.0",
        "account": account,
        "issue": issue,
        "worker_id": worker_id,
        "source": "unknown",
        "items": [],
        "warning": WARNING,
        "execution_authorized": False,
    }
    if include_receipts is None:
        include_receipts = os.environ.get("MADK_TRIAGE_RECEIPTS") == "1"
    include_receipts = include_receipts and account == SHARED
    selector = {"account": account, "issue": issue, "worker_id": worker_id}
    if live:
        refresh = inspect_team(directory, **selector, live=True)
        if refresh["status"] != "refreshed" or refresh["error_code"]:
            return result
    snapshot = inspect_team(directory, **selector)
    if snapshot["status"] != "offline" or snapshot["error_code"]:
        return result
    items = []
    for item in snapshot["candidates"]:
        identifier = item["comment_id"]
        checked = precheck(directory, **selector, comment_id=identifier, live=False)
        state = _state(item, checked)
        label = LABELS[state]
        if include_receipts:
            hint = receipt_label(directory, worker_id, issue, item)
            label = f"{hint} · {label}"
            # The original text CLI overrides labels for ambiguous reservations.
            if item["stage"] == "reserved" and state == "unknown":
                result["warning"] += f" {item['task_id']}（{identifier}）· {hint}。"
        items.append(
            {
                "task_id": item["task_id"],
                "updated_at": item["updated_at"],
                "url": f"{URL}/{issue}#issuecomment-{identifier}",
                "stage": item["stage"],
                "state": state,
                "label": label,
            }
        )
    # Recheck the local snapshot so a concurrent refresh cannot silently mix versions.
    if inspect_team(directory, **selector) != snapshot:
        return result
    result.update(source="refreshed" if live else "cache", items=items)
    return result
