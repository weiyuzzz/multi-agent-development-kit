"""Read only explicit, offline JSONL snapshot copies."""

import json
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from madk_core.session_control import Target

WORKER = {
    "confirmed": "已确认", "failed": "失败", "rejected": "拒绝",
    "cancelled": "取消", "unsupported": "不支持", "sent": "缺失",
    "unknown": "未知", "pending": "待回执", "awaiting_approval": "待审批",
}
LEADER = {"known": "已知", "synced": "已同步", "failed": "失败", "pending": "待同步"}
ACTIONS = {"pause": "暂停", "resume": "恢复", "append": "追加"}


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate field")
    return result


def _tag(values):
    return sha256(json.dumps(values).encode()).hexdigest()[:16]


def _load(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("regular copy required")
    with path.open(encoding="utf-8") as source:
        for line in source:
            data = json.loads(line, object_pairs_hook=_unique)
            if data["schema_version"] != 1 or data.get("lease") != "held":
                raise ValueError("unsupported snapshot")
            cmd = data["command"]
            target = Target(**cmd["target"])
            task = data.get("task_id", target.assignment_id)
            for field in (task, cmd["command_id"], cmd["action"]):
                if not isinstance(field, str) or not field.strip():
                    raise ValueError("invalid identifier")
            if cmd["channel"] not in ("direct", "leader"):
                raise ValueError("invalid channel")
            yield target, task, cmd, data


def timeline(path: Path, *, project=None, task=None, session=None):
    groups = {}
    latest = {}
    for target, task_id, cmd, data in _load(path):
        if any(want is not None and want != actual for want, actual in (
            (project, target.project_id), (task, task_id), (session, target.session_id)
        )):
            continue
        scope = (target.project_id, target.agent_id, target.assignment_id, target.session_id)
        key = (*scope, cmd["command_id"])
        group = groups.setdefault(key, {
            "scope": _tag(scope), "id": _tag(key), "issued_at": None,
            "channel": cmd["channel"], "action": ACTIONS.get(cmd["action"], "其他"),
            "observations": [], "issues": set(), "_identity": (task_id, cmd, data.get("issued_at")),
            "_seen": set(),
        })
        issues = group["issues"]
        if group["_identity"] != (task_id, cmd, data.get("issued_at")):
            issues.add("ID 冲突")
            continue
        raw = data.get("issued_at")
        try:
            stamp = datetime.fromisoformat(raw)
            if stamp.tzinfo is None:
                raise ValueError
            stamp = stamp.astimezone(UTC).isoformat(timespec="microseconds")
        except (TypeError, ValueError, OverflowError):
            issues.add("发出时间缺失或无效")
            stamp = None
        worker, leader = data.get("worker"), data.get("leader")
        attempts = data.get("attempts")
        state = data.get("session_state")
        fingerprint = (worker, leader, attempts, state, data.get("decision"), data.get("online_status"))
        if fingerprint in group["_seen"]:
            continue
        group["_seen"].add(fingerprint)
        history = group["observations"]
        if stamp and not history:
            if stamp <= latest.get(scope, ""):
                issues.add("发出乱序或同刻")
            latest[scope] = max(stamp, latest.get(scope, ""))
            group["issued_at"] = stamp
        if type(attempts) is not int or not 0 <= attempts <= 2147483647:
            issues.add("同步次数缺失")
            attempts = None
        if worker not in WORKER or worker in ("sent", "unknown", "pending", "awaiting_approval"):
            issues.add("Worker 回执缺失或待核")
        if leader != ("known" if cmd["channel"] == "leader" else "synced"):
            issues.add("Leader 同步待核")
        if state not in ("running", "paused"):
            issues.add("会话待核")
        if data.get("online_status", "online") != "online":
            issues.add("在线状态待核")
        observation = {
            "worker": WORKER.get(worker, "缺失或未知"),
            "leader": LEADER.get(leader, "缺失或未知"), "attempts": attempts,
        }
        if history:
            prev = history[-1]
            if attempts is not None and prev["attempts"] is not None:
                if attempts < prev["attempts"]:
                    issues.add("同步乱序")
                if attempts > prev["attempts"] + 1:
                    issues.add("同步缺口")
            if prev["worker"] in ("已确认", "失败", "拒绝", "取消", "不支持") and (
                prev["worker"] != observation["worker"]
            ):
                issues.add("回执冲突")
        history.append(observation)

    rows = list(groups.values())
    for row in rows:
        del row["_identity"], row["_seen"]
        row["issues"] = sorted(row["issues"])
    rows.sort(key=lambda row: row["issued_at"] or "~")
    return {
        "schema_version": 1, "count": len(rows), "commands": rows,
        "status": "待复核（仅历史快照，无法验证连续性与在线状态）",
    }
