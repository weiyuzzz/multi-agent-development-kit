"""Read-only verification of an operator-mapped team notification."""

import json
import re
from datetime import datetime
from pathlib import Path

from madk_core.assignment_inbox import TIMESTAMP
from madk_core.assignment_inbox.identity import CLOUD, MAC, SHARED
from madk_core.assignment_inbox.team import ACCOUNTS, ISSUES
from madk_core.intake_audit.__main__ import evaluate, git

REPO = "weiyuzzz/multi-agent-development-kit"
FULL_REVISION = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")

REASONS = {
    "invalid_input": "输入文件缺失、无效或不可读取。",
    "legacy_notification": "通知版本不支持团队核验。",
    "notification_unknown": "通知来源状态未知。",
    "wrong_account": "通知账号与指定账号不一致。",
    "notification_missing": "指定评论在通知中缺失或存在冲突。",
    "notification_invalid": "通知字段或 Issue 归属无效。",
    "mapping_missing": "缺少由操作者确认的正式映射，待人工核实。",
    "mapping_invalid": "正式映射的字段或版本无效。",
    "mapping_conflict": "正式映射与通知账号、评论、任务或 Issue 不一致。",
    "notification_version_conflict": "通知与正式映射的评论更新时间不一致。",
    "notification_withdrawn": "通知已撤回或不再可见。",
    "notification_reserved": "通知仍处于预留阶段。",
    "snapshot_missing": "需要操作者指定本地项目检出及完整提交 SHA。",
    "revision_conflict": "映射中的完整提交与指定版本不一致。",
    "assignment_scope_conflict": "本地分配的项目、Issue 或分配编号与映射不符。",
    "wrong_worker": "本地分配的 Worker 与映射不符。",
    "reserved_or_rework": "本地分配不处于可继续核验的 Active 阶段。",
    "stale_revision": "本地 Git HEAD 与指定提交不一致。",
    "missing_committed_evidence": "指定提交缺少所需的正式证据。",
    "event_conflict": "本地事件记录冲突，需要人工对账。",
    "assignment_blocked": "本地领取核对发现阻塞条件。",
    "evidence_unknown": "本地领取核对证据不足或无法读取。",
    "local_checks_matched": "本地记录匹配，待有权限的操作者核实实时证据。",
}

EVENT_CONFLICTS = {
    "partition_conflict",
    "event_conflict",
    "event_replay_or_invalid_identity",
    "assignment_event_conflict",
    "handoff_chain_conflict",
    "handoff_conflict",
    "delivery_conflict",
    "release_conflict",
    "release_order_conflict",
    "competing_assignment",
    "assignment_creation_unverified",
}
NOTICE_KEYS = {"schema_version", "account", "issue", "status", "error_code", "candidates"}
ITEM_KEYS = {"comment_id", "updated_at", "task_id", "stage", "change"}
MAPPING_KEYS = {
    "schema_version",
    "account",
    "comment_id",
    "updated_at",
    "task_id",
    "issue_ref",
    "project_id",
    "worker_agent_id",
    "assignment_id",
    "revision",
}


def _result(status, code):
    return {
        "schema_version": "1.0",
        "status": status,
        "reason_code": code,
        "reason": REASONS[code],
        "blockers": [REASONS[code]],
        "execution_authorized": False,
    }


def _positive(value):
    return type(value) is int and 0 < value < 2**63


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _timestamp(value):
    if not _matches(TIMESTAMP, value):
        return False
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return False
    return True


def _mapping_valid(mapping, scoped):
    return (
        isinstance(mapping, dict)
        and mapping.keys() == (MAPPING_KEYS | {"worker_id"} if scoped else MAPPING_KEYS)
        and mapping["schema_version"] == ("2.0" if scoped else "1.0")
        and _positive(mapping["comment_id"])
        and _timestamp(mapping["updated_at"])
        and _matches(FULL_REVISION, mapping["revision"])
        and isinstance(mapping["project_id"], str)
        and bool(mapping["project_id"].strip())
        and all(_matches(IDENTIFIER, mapping[key]) for key in ("worker_agent_id", "assignment_id"))
    )


def _audit_reason(audited):
    reason = audited["reason"]
    if reason in EVENT_CONFLICTS:
        return "event_conflict"
    if reason in REASONS:
        return reason
    return "assignment_blocked" if audited["status"] == "blocked" else "evidence_unknown"


def _verify_snapshot(project, revision, mapping):
    audited = evaluate(project, revision, mapping["worker_agent_id"], mapping["assignment_id"])
    if audited["status"] != "needs_live_check":
        return _result(audited["status"], _audit_reason(audited))

    # Reuse the same transport-disabled reader and the same immutable commit
    # when binding the successful audit to the operator-selected notification.
    try:
        project = project.resolve()
        spec = f"{revision}:.madk/assignments/{mapping['assignment_id']}.json"
        if int(git(project, "cat-file", "-s", spec)) > 1024 * 1024:
            return _result("unknown", "evidence_unknown")
        packet = json.loads(git(project, "cat-file", "blob", spec))
        head = git(project, "rev-parse", "--verify", "HEAD^{commit}").strip()
    except (OSError, ValueError, RecursionError):
        return _result("unknown", "evidence_unknown")
    if head != revision:
        return _result("unknown", "stale_revision")
    if not isinstance(packet, dict):
        return _result("unknown", "evidence_unknown")
    if any(packet.get(key) != mapping[key] for key in ("project_id", "issue_ref", "assignment_id")):
        return _result("blocked", "assignment_scope_conflict")
    if packet.get("preferred_worker_agent_id") != mapping["worker_agent_id"]:
        return _result("blocked", "wrong_worker")
    if packet.get("assignment_type") != "active":
        return _result("blocked", "reserved_or_rework")
    return _result("needs_live_check", "local_checks_matched")


def check(
    notification, account, comment_id, *, worker_id=None, mapping=None, project=None, revision=None
):
    if (
        not isinstance(notification, dict)
        or not isinstance(account, str)
        or account not in ACCOUNTS
    ):
        return _result("unknown", "notification_invalid")
    scoped = worker_id is not None
    if notification.get("schema_version") != ("3.0" if scoped else "2.0"):
        return _result("unknown", "legacy_notification")
    if scoped and (
        account != SHARED
        or notification.get("worker_id") != worker_id
        or (worker_id, notification.get("issue")) not in ((MAC, 52), (CLOUD, 53))
    ):
        return _result("blocked", "wrong_worker")
    if notification.keys() != (NOTICE_KEYS | {"worker_id"} if scoped else NOTICE_KEYS):
        return _result("unknown", "notification_invalid")
    if notification.get("account") != account:
        return _result("blocked", "wrong_account")
    if (
        notification.get("status") not in ("offline", "refreshed")
        or notification.get("error_code") is not None
    ):
        return _result("unknown", "notification_unknown")
    issue = notification.get("issue")
    candidates = notification.get("candidates")
    if (
        type(issue) is not int
        or (not scoped and issue not in ISSUES)
        or not _positive(comment_id)
        or not isinstance(candidates, list)
    ):
        return _result("unknown", "notification_invalid")
    matches = [
        item
        for item in candidates
        if isinstance(item, dict) and item.get("comment_id") == comment_id
    ]
    if len(matches) != 1:
        return _result("unknown", "notification_missing")
    item = matches[0]
    task_pattern = re.compile(rf"MADK-{issue}-R[1-9][0-9]*(?:-F[1-9][0-9]*)?")
    if (
        item.keys() != ITEM_KEYS
        or not _positive(item.get("comment_id"))
        or not _matches(task_pattern, item.get("task_id"))
        or not _timestamp(item.get("updated_at"))
        or item.get("stage") not in ("candidate", "reserved")
        or item.get("change") not in ("new", "edited", "withdrawn", "cached")
        or (notification["status"] == "offline") != (item["change"] == "cached")
    ):
        return _result("unknown", "notification_invalid")
    if mapping is None:
        return _result("manual_check", "mapping_missing")
    if not _mapping_valid(mapping, scoped):
        return _result("unknown", "mapping_invalid")
    if scoped and (
        mapping["worker_id"] != worker_id
        or mapping["worker_agent_id"] in (MAC, CLOUD)
        and mapping["worker_agent_id"] != worker_id
    ):
        return _result("blocked", "wrong_worker")
    issue_ref = f"{REPO}#{issue}"
    if any(
        mapping[key] != value
        for key, value in (
            ("account", account),
            ("comment_id", comment_id),
            ("task_id", item["task_id"]),
            ("issue_ref", issue_ref),
        )
    ):
        return _result("blocked", "mapping_conflict")
    if item["change"] == "withdrawn":
        return _result("blocked", "notification_withdrawn")
    if item["stage"] == "reserved":
        return _result("blocked", "notification_reserved")
    if mapping["updated_at"] != item["updated_at"]:
        return _result("unknown", "notification_version_conflict")
    if project is None or not _matches(FULL_REVISION, revision):
        return _result("unknown", "snapshot_missing")
    if revision != mapping["revision"]:
        return _result("unknown", "revision_conflict")
    return _verify_snapshot(Path(project), revision, mapping)
