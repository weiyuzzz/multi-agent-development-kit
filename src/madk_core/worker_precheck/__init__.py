"""Single-notice read-only Worker precheck."""

from madk_core.assignment_inbox import InboxError
from madk_core.assignment_inbox.identity import scope
from madk_core.assignment_inbox.team import ISSUES, inspect_team
from madk_core.candidate_check import check

from .history import classify

HISTORY = {
    "unknown": "未取得完整历史，待人工核对。",
    "missing": "历史证据缺失或不可读，请刷新后人工核对。",
    "changed": "评论版本或缓存并发变化，请重新核对。",
    "conflict": "同任务历史冲突或替换链不明确，待人工核对。",
    "single": "单条可见派单。",
    "superseded": "旧预留已被明确替代，禁止继续领取。",
    "replacement": "新首项明确替代旧预留，仍需独立核验资格。",
    "withdrawn": "候选已撤回或不再可见，待人工核对。",
}

NEXT = {
    "blocked": "停止领取，请 Leader 核对阻塞项。",
    "manual_check": "请操作者核实正式映射。",
    "unknown": "请核对输入和本地证据后重试。",
    "needs_live_check": "请授权操作者实时核验账号、会话及执行位。",
}


def report(status, reason, source="未知", item=None, mapped=False, history="unknown"):
    item = item or {}
    stage = {"reserved": "预留", "candidate": "首项候选"}.get(item.get("stage"), "未知")
    if item.get("change") == "withdrawn":
        stage = "撤回或不再可见"
    version = item.get("updated_at", "未知")
    return {
        "schema_version": "1.1",
        "history_status": history,
        "status": status,
        "notification_version": version,
        "checklist": [
            f"通知来源 · {source}",
            f"评论版本 · {version}",
            f"派单阶段 · {stage}",
            "可信映射 · 已提供" if mapped else "可信映射 · 缺失",
            f"核验结果 · {reason}",
            f"派单历史 · {HISTORY[history]}",
            "执行权 · 未授予",
        ],
        "next_step": NEXT[status],
        "execution_authorized": False,
    }


def identify(result, worker_id, account, issue, comment_id):
    if worker_id is not None:
        result.update(
            schema_version="2.0",
            worker_id=worker_id,
            account=account,
            issue=issue,
            comment_id=comment_id,
        )
        result["checklist"].insert(0, f"Worker · {worker_id} · {account} · #{issue} · {comment_id}")
    return result


def precheck(
    directory,
    account,
    issue,
    comment_id,
    *,
    worker_id=None,
    live=False,
    mapping=None,
    project=None,
    revision=None,
):
    try:
        scoped = scope(directory, account, issue, worker_id, ISSUES)
    except InboxError:
        output = report("unknown", "Worker、账号或 Issue 范围不匹配，待人工核实。")
    else:
        output = _run(
            directory,
            account,
            issue,
            comment_id,
            scoped,
            worker_id,
            live=live,
            mapping=mapping,
            project=project,
            revision=revision,
        )
    return identify(output, worker_id, account, issue, comment_id)


def _run(
    directory,
    account,
    issue,
    comment_id,
    scoped,
    worker_id,
    *,
    live=False,
    mapping=None,
    project=None,
    revision=None,
):
    selector = {"worker_id": worker_id} if worker_id else {}
    mapped = mapping is not None
    notice = inspect_team(directory, **selector, account=account, issue=issue, live=live)
    if notice["error_code"]:
        return report("unknown", "读取失败，通知状态未知。", mapped=mapped)
    source = "本轮公开扫描" if live else "历史缓存，可能过期"
    items = [row for row in notice["candidates"] if row["comment_id"] == comment_id]
    if live and not items:
        # An unchanged version is absent from the delta. Consult the scoped
        # snapshot only after a complete successful scan.
        notice = inspect_team(directory, **selector, account=account, issue=issue)
        items = [row for row in notice["candidates"] if row["comment_id"] == comment_id]
        source = "本轮扫描后回读缓存"
    if len(items) != 1 or notice["error_code"]:
        return report("unknown", "未找到唯一可见版本，请核对账号及评论。", source, mapped=mapped)
    if worker_id is not None and (
        notice.get("schema_version") != "3.0"
        or notice.get("worker_id") != worker_id
        or notice.get("account") != account
        or notice.get("issue") != issue
    ):
        return report("unknown", "通知身份或版本不符。", source, mapped=mapped)
    item = items[0]
    if item["change"] == "withdrawn":
        return report("blocked", "候选已撤回或不再可见。", source, item, mapped, "withdrawn")
    history = classify(scoped, account, issue, item)
    if history == "superseded":
        return report("blocked", HISTORY[history], source, item, mapped, history)
    if item["stage"] == "reserved":
        return report("blocked", "预留尚未转执行。", source, item, mapped, history)
    if history not in ("single", "replacement"):
        return report("unknown", "需人工核对派单历史。", source, item, mapped, history)
    result = check(
        notice,
        account,
        comment_id,
        worker_id=worker_id,
        mapping=mapping,
        project=project,
        revision=revision,
    )
    if history != classify(scoped, account, issue, item):
        return report("unknown", "历史在核验期间发生变化。", source, item, mapped, "changed")
    output = report(result["status"], result["reason"], source, item, mapped, history)
    if not live and result["status"] == "needs_live_check":
        output["next_step"] = "缓存可能过期，请用 --live 复查通知并由授权操作者实时核验。"
    return output
