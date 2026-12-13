"""A self-contained, read-only view of authorized monitoring snapshots."""

from collections import Counter
from html import escape

from .layout import page

LABELS = {
    "active": "执行中",
    "reserved": "已预留",
    "blocked": "受阻",
    "handed_off": "待交接",
    "in_review": "评审中",
    "ready": "就绪",
    "rework_queued": "待返工",
    "superseded": "已替代",
    "completed": "已完成",
    "cancelled": "已取消",
    "unknown": "未知",
    "held": "持有",
    "released": "已释放",
    "release_requested": "申请释放",
    "created": "已创建",
    "waiting_input": "等待输入",
    "ended": "已结束",
    "online": "在线",
    "offline": "离线",
    "enabled": "已启用",
    "disabled": "已禁用",
    "retiring": "退出中",
    "removed": "已移除",
    "fresh": "正常",
    "stale": "已过期",
}


def _badge(status):
    return f'<span class="badge {escape(status)}">{LABELS[status]}</span>'


def _time(value):
    if not value:
        return "未知"
    return escape(value.replace("T", " ").split(".")[0].rstrip("Z")) + " UTC"


def _task(row, sessions):
    session = sessions.get(row["session_id"])
    if session and (
        session["agent_id"] != row["agent_id"] or session["assignment_id"] != row["assignment_id"]
    ):
        session = None
    state = session["status"] if session else "unknown"
    freshness = session["freshness"] if session else "unknown"
    status = row["status"]
    issue = escape(row["issue_ref"])
    return f"""<details data-state="{escape(status)}">
    <summary><span><b>{issue}</b><small>{escape(row["assignment_id"])}</small></span>
    <span>{escape(row["agent_id"])}</span><span>{_badge(status)}</span>
    <span>租约 · {LABELS[row["lease_status"]]}</span></summary>
    <div class="extra">会话 {escape(row["session_id"] or "未知")} · {LABELS[state]}
    <br>心跳 {LABELS[freshness]} · {_time(session["heartbeat_at"] if session else None)}</div>
    </details>"""


def _worker(row):
    name = escape(row["agent_id"])
    quota = row["quota_remaining_percent"]
    remaining = "未知" if quota == "unknown" else f"{quota}%"
    return f"""<details><summary><strong>{name}</strong>{_badge(row["availability"])}
    <small>{LABELS[row["membership"]]} · 心跳{LABELS[row["freshness"]]}</small></summary>
    <div class="extra">派单 {escape(row["assignment_id"] or "无记录")}<br>
    最近心跳 {_time(row["heartbeat_at"])}<br>剩余额度 {remaining} · 观测来源与时间未知</div></details>"""


def _panel(project, data, stamp):
    tasks, workers = data["assignments"], data["workers"]
    sessions = {s["session_id"]: s for s in data["sessions"]}
    online = sum(w["availability"] == "online" for w in workers)
    stale = sum(w["freshness"] == "stale" for w in workers)
    unknown = sum(s["status"] == "unknown" for s in sessions.values())
    counts = Counter(t["status"] for t in tasks)
    pending = counts["handed_off"]
    blocked = counts["blocked"]
    attention = blocked + pending + unknown + stale
    health = "需关注" if attention else ("暂无数据" if not any(data.values()) else "已采集")
    options = "".join(
        f'<option value="{k}">{LABELS[k]} ({counts[k]})</option>'
        for k in LABELS
        if counts[k] or k in ("active", "blocked")
    )
    rows = "".join(_task(t, sessions) for t in tasks)
    people = "".join(_worker(w) for w in workers) or "<p>暂无 Worker</p>"
    return f"""<section hidden>
    <div class="heading"><div><h1>{escape(project)} <span class="badge">{health}</span></h1>
    <small>查询于 {_time(stamp)} · 同步时间未知</small></div>
    <div class="notice">受阻 {blocked}　待交接 {pending}　未知会话 {unknown}　过期心跳 {stale}</div></div>
    <div class="stats">
    <a href="#tasks"><small>派单总数</small><b>{len(tasks)}</b>查看全部</a>
    <a href="#tasks" data-filter="active"><small>执行中</small><b>{counts["active"]}</b>已预留 {counts["reserved"]}</a>
    <a href="#tasks" data-filter="blocked"><small>受阻派单</small><b>{blocked}</b>查看受阻</a>
    <a href="#workers"><small>在线 Worker</small><b>{online} / {len(workers)}</b>查看成员</a>
    </div>
    <div class="grid"><article class="tasks" tabindex="-1">
    <header><h2>派单队列</h2><select aria-label="派单状态"><option value="">全部状态</option>{options}</select></header>
    <div class="columns"><span>Issue / 派单</span><span>Worker</span><span>状态</span><span>租约</span></div>
    {rows}<p role="status">暂无匹配派单</p></article>
    <article class="workers" tabindex="-1"><header><h2>Worker 状态</h2><small>{len(workers)} 位成员</small></header>{people}</article></div>
    </section>"""


def render(api, session, projects):
    """Only pass host-selected projects. Never serialize a partial or denied response."""
    panels = {}
    for project in projects:
        data = {}
        for resource in ("summary", "assignments", "workers", "sessions"):
            result = api.read(
                {"method": "GET", "project_id": project, "resource": resource}, session=session
            )
            if result.get("project_id") != project or result.get("resource") != resource:
                raise PermissionError("overview unavailable")
            data[resource] = result["data"]
        summary = data.pop("summary")
        if summary != {key: len(rows) for key, rows in data.items()}:
            raise ValueError("inconsistent snapshot")
        panels[project] = _panel(project, data, result["as_of"])
    if not panels:
        raise PermissionError("overview unavailable")
    return page(panels)
