"""Compare local PR observations. No network, publication or review decisions."""

from collections import Counter
from datetime import UTC, datetime

from ..public_progress.github import REPO
from ..public_progress.snapshot import read_snapshot
from ..review_watch.reviews import read_reviews

LABELS = {
    "same": "一致",
    "changed": "同号 HEAD 变更",
    "added": "新增",
    "not_visible": "不再可见",
    "recheck": "需重查",
}
WARNINGS = {
    "report_unknown": "待审报告缺失、损坏或无法核实",
    "report_stale": "待审报告已过期",
    "cache_unknown": "进度缓存缺失、不完整或已过期",
    "cache_changed": "读取期间进度缓存换代",
    "older_cache": "进度观测早于报告",
    "ambiguous_single": "单项在线报告无法证明覆盖全部开放 PR",
    "batch_limit": "在线报告超过批次上限",
    "historical": "报告含历史单项，不能作为开放清单",
    "same_time_conflict": "同一观测时间的数据不一致",
}


def _now():
    return datetime.now(UTC)


def _heads(snapshot):
    if (
        snapshot["repository"] != REPO
        or snapshot["status"] != "fresh"
        or not snapshot["complete"]
        or snapshot["error_code"] is not None
        or not isinstance(snapshot["pull_requests"], list)
    ):
        return None
    rows = snapshot["pull_requests"]
    heads = {row["number"]: row["head_sha"] for row in rows}
    if len(heads) != len(rows) or len(rows) != snapshot["pr_count"]:
        return None
    return heads


def compare(review_dir, cache_dir):
    # Each cache read is one SQLite transaction. Require the observation to
    # remain stable around the single pinned review generation.
    before = read_snapshot(cache_dir)
    status, freshness, report = read_reviews(review_dir, _now)
    cache = read_snapshot(cache_dir)
    new = _heads(cache)
    old = {}
    reasons = []
    source = observed = None
    if status != 200:
        reasons.append("report_stale" if freshness == "stale" else "report_unknown")
    else:
        observed = report["observed_at"]
        source = report["source"]
        old = {row["pr"]: row["head"] for row in report["items"]}
        if any("closed" in row["reasons"] for row in report["items"]):
            reasons.append("historical")
        elif source == "live" and len(old) > 10:
            reasons.append("batch_limit")
        elif source == "live" and len(old) == 1:
            reasons.append("ambiguous_single")
    if new is None:
        reasons.append("cache_unknown")
    elif before != cache:
        reasons.append("cache_changed")
    elif observed:
        delta = datetime.fromisoformat(cache["observed_at"]) - datetime.fromisoformat(observed)
        if delta.total_seconds() < 0:
            reasons.append("older_cache")
        elif not delta and old != new:
            reasons.append("same_time_conflict")

    rows = []
    for number in sorted(old.keys() | (new or {}).keys()):
        previous = old.get(number)
        current = (new or {}).get(number)
        if reasons and not (reasons == ["ambiguous_single"] and previous and current):
            state = "recheck"
        elif previous is None:
            state = "added"
        elif current is None:
            state = "not_visible"
        elif previous != current:
            state = "changed"
        else:
            state = "same"
        rows.append({"pr": number, "report_head": previous, "cache_head": current, "state": state})
    return {
        "schema_version": "1.0",
        "repository": REPO,
        "report_source": source,
        "report_observed_at": observed,
        "cache_observed_at": cache["observed_at"] if new is not None else None,
        "warnings": reasons,
        "items": rows,
    }


def summary(result):
    counts = Counter(item["state"] for item in result["items"])
    breakdown = "，".join(f"{label} {counts[state]}" for state, label in LABELS.items())
    lines = [
        f"{REPO} 待审清单核对（仅比较 HEAD，不作合并判断）",
        f"报告 {result['report_observed_at'] or '未知'}，缓存 {result['cache_observed_at'] or '未知'}",
        f"共 {len(result['items'])} 项，{breakdown}",
    ]
    lines.extend(f"需重查 · {WARNINGS[code]}" for code in result["warnings"])
    for item in result["items"]:
        number = item["pr"]
        valid = type(number) is int and 0 < number < 2**63
        state = item["state"]
        line = (
            f"#{number if valid else '?'} · {LABELS[state]} · "
            f"{item['report_head'] or '—'} → {item['cache_head'] or '—'}"
        )
        if valid and state in ("changed", "recheck"):
            line += f" · https://github.com/{REPO}/pull/{number}"
        lines.append(line)
    if not result["items"] and not result["warnings"]:
        lines.append("两份清单均为空。")
    return "\n".join(lines)
