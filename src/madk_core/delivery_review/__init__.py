"""Join one public delivery declaration to a fresh, same-repository PR check."""

from madk_core import receipt_observer
from madk_core import review_inbox as inbox

from .public import comments


def review(directory, worker, issue, identifier, *, live=False, account=None):
    declaration = receipt_observer.observe(
        directory,
        worker,
        issue,
        identifier,
        live=live,
        reader=comments(issue) if live else None,
        account=account,
    )
    result = {
        "schema_version": 1,
        "declaration": declaration,
        "current": None,
        "status": "未知" if live else "仅历史",
        "reason": declaration["reason"] if live else "离线不检查当前 PR",
        "manual": ["复核派单与改动范围", "核实停工和执行位释放", "人工审核代码与测试"],
        "merge_authorized": False,
    }
    if not live or declaration["status"] != "observed":
        return result
    events = declaration["receipts"]
    sequence = [kind for event in events for kind in event["statements"]]
    if sequence != ["ACCEPTED", "DELIVERED", "STOPPED"] or "sha" not in events[1]:
        result["reason"] = "缺少唯一交付或停工声明"
        return result
    number, sha = events[1]["pr"], events[1]["sha"]
    report = inbox.observe(live=True, number=number)
    if report["error"] or len(report["items"]) != 1:
        result["reason"] = report["error"] or "未找到唯一 PR"
        return result
    row = report["items"][0]
    if row["pr"] != number or report["repository"] != inbox.REPO:
        result["reason"] = "仓库或编号不符"
        return result
    result["current"] = {key: value for key, value in row.items() if key != "green"}
    try:
        pr, _ = inbox._get(f"pulls/{number}")
        if any(pr[side]["repo"]["full_name"] != inbox.REPO for side in ("base", "head")):
            result["reason"] = "非同仓 PR"
            return result
        expected = (
            number,
            row["head"],
            row["draft"],
            row["target"],
            "closed" if "closed" in row["reasons"] else "open",
        )
        if inbox._identity(pr) != expected or row["head"] != sha:
            result["reason"] = "PR 状态或 HEAD 漂移"
            return result
    except (inbox.Incomplete, ValueError, KeyError, TypeError, RecursionError):
        result["reason"] = "同仓回读失败"
        return result
    if pr["state"] == "closed":
        result.update(status="已关闭历史", reason="仅供追溯")
    elif row["target"] != "main":
        result["reason"] = "目标分支不符"
    elif not row["green"] or row["ci"] != dict.fromkeys(inbox.CELLS, "success"):
        result["reason"] = "CI 未全部核实通过"
    else:
        result.update(status="提醒人工审查", reason="草稿" if row["draft"] else "仍需人工审核")
    return result
