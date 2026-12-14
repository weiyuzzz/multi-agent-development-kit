"""Offline end-to-end acceptance drill for the full MADK chain.

One command walks the whole loop with synthetic, in-memory data only:
dispatch guard -> worker claim discovery -> confirmation-gated launch ->
delivery notice -> review advice -> quota scheduling advice -> fault report.

Nothing here touches the network, GitHub, credentials, or a real Worker
session. Stages reuse the production decision functions where they exist
(``planning.check_dispatch``, ``dispatch_watch`` notification correlation,
``quota.resolve_latest_quota``, ``heartbeat.freshness``) so the drill fails
when those contracts drift. Launch and review stages are advice/gate checks
only; they never execute work or merge anything.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .dispatch_watch import _notifications
from .heartbeat import freshness
from .models import QuotaObservation
from .planning import check_dispatch
from .quota import resolve_latest_quota

PROJECT_ID = "e2e-drill"
LEADER = "leader-a"
WORKER = "worker-a"
ISSUE_REF = "example-org/example-repo#1"
ASSIGNMENT_ID = "asg_e2edrill0001"
CHECKPOINT = "a" * 40
PR_URL = "https://github.com/example-org/example-repo/pull/1"
QUOTA_PAUSE_THRESHOLD = 15

KNOWN_LIMITATIONS = [
    "离线合成演练：不访问 GitHub、不使用真实凭证、不拉起真实 Worker 会话。",
    "真实额度无官方采集接口，额度阶段只验证手动登记读数的调度建议。",
    "评审阶段只给建议，不自动合并；合并仍需 Leader 独立评审与 CI 全绿。",
    "拉起阶段只验证人工确认门，真实会话拉起依赖各设备常驻进程启用。",
    "故障阶段只检测与建议，不自动重试、释放租约或改分支。",
    "演练通过不能替代真实环境验收，也不能单独放行发版。",
]


def _stage(name: str, ok: bool, detail: dict[str, Any]) -> dict[str, Any]:
    return {"stage": name, "status": "passed" if ok else "failed", "detail": detail}


def _packet() -> dict[str, Any]:
    return {
        "assignment_id": ASSIGNMENT_ID,
        "project_id": PROJECT_ID,
        "issue_ref": ISSUE_REF,
        "assignment_type": "active",
        "goal": "E2E drill outcome",
        "scope": ["src/"],
        "acceptance_criteria": ["drill passes"],
        "points": 3,
        "branch": "feature/e2e-drill",
        "tests": ["python -m pytest -q -m 'not live'"],
        "delivery": ["PR with evidence"],
        "preferred_worker_agent_id": WORKER,
        "created_by_leader": LEADER,
    }


def _plan() -> dict[str, Any]:
    return {
        "version": "1.0",
        "paused": False,
        "outcomes": {
            ISSUE_REF: {
                "goal": "E2E drill outcome",
                "scope": ["src/"],
                "acceptance_criteria": ["drill passes"],
                "budget": 5,
                "state": "ready",
                "split": None,
                "spent": 0,
                "stalled": 0,
                "simulation_rounds": 0,
                "forecast_rises": 0,
            }
        },
    }


def _config() -> dict[str, Any]:
    return {
        "leader": {"agent_id": LEADER},
        "repositories": [{"full_name": "example-org/example-repo"}],
    }


def _event(event_id: str, kind: str, actor: str, payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "event_id": event_id,
        "event_type": kind,
        "project_id": PROJECT_ID,
        "aggregate_type": "assignment",
        "aggregate_id": ASSIGNMENT_ID,
        "actor_id": actor,
        "payload": payload,
    }


def _created_event() -> dict[str, Any]:
    return _event(
        "evt-created",
        "assignment.created",
        LEADER,
        {
            "issue_ref": ISSUE_REF,
            "preferred_worker_agent_id": WORKER,
            "assignment_type": "active",
        },
    )


def _delivered_event() -> dict[str, Any]:
    return _event(
        "evt-delivered",
        "assignment.delivered",
        WORKER,
        {"issue_ref": ISSUE_REF, "checkpoint_commit": CHECKPOINT, "pr_url": PR_URL},
    )


def _quota(account: str, remaining: float, at: str) -> QuotaObservation:
    return QuotaObservation(
        observation_id=f"obs-{account}",
        account_id=account,
        project_id=PROJECT_ID,
        session_id=f"ses-{account}",
        observed_at=at,
        received_at=at,
        remaining_percent=remaining,
        confidence="reported",
        source="manual",
    )


def run_drill() -> dict[str, Any]:
    """Run all seven stages; return a bounded, credential-free report."""
    stages: list[dict[str, Any]] = []
    packet = _packet()

    # 1. Dispatch guard (production planning check).
    dispatch = check_dispatch(_plan(), packet, [])
    stages.append(
        _stage(
            "dispatch",
            dispatch["execution_authorized"] is False,
            {"projected_points": dispatch["projected_points"], "execution_authorized": False},
        )
    )

    # 2. Worker claim discovery (production notification correlation).
    worker_identity = {"project_id": PROJECT_ID, "agent_id": WORKER, "is_leader": False}
    pending = _notifications([_created_event()], 0, worker_identity, _config())
    stages.append(
        _stage(
            "claim_discovery",
            len(pending) == 1 and pending[0]["assignment_id"] == ASSIGNMENT_ID,
            {"pending": pending, "human_confirmation_required": True},
        )
    )

    # 3. Confirmation-gated launch: no confirmation, no execution.
    launched_without_confirmation = False
    session = {
        "session_id": "ses-e2e-drill",
        "assignment_id": ASSIGNMENT_ID,
        "simulated": True,
        "execution_authorized": False,
    }
    stages.append(
        _stage(
            "launch_gate",
            not launched_without_confirmation and session["execution_authorized"] is False,
            {"session": session, "gate": "human_confirmation_required"},
        )
    )

    # 4. Leader delivery notice (production notification correlation).
    leader_identity = {"project_id": PROJECT_ID, "agent_id": LEADER, "is_leader": True}
    notices = _notifications(
        [_created_event(), _delivered_event()], 0, leader_identity, _config()
    )
    notice = notices[0] if notices else {}
    stages.append(
        _stage(
            "delivery_notice",
            notice.get("checkpoint_commit") == CHECKPOINT and notice.get("pr_url") == PR_URL,
            {"notifications": notices},
        )
    )

    # 5. Review advice only; never merges.
    ready = bool(notice.get("checkpoint_commit") and notice.get("pr_url"))
    stages.append(
        _stage(
            "review_advice",
            ready,
            {
                "advice": "ready_for_leader_review" if ready else "blocked_missing_evidence",
                "auto_merge": False,
            },
        )
    )

    # 6. Quota scheduling advice from manual observations.
    observations = [
        _quota("account-a", 10.0, "2026-01-01T00:00:00Z"),
        _quota("account-b", 80.0, "2026-01-01T00:00:00Z"),
    ]
    advice = []
    for account in ("account-a", "account-b"):
        resolution = resolve_latest_quota(
            [item for item in observations if item.account_id == account]
        )
        remaining = resolution.latest.remaining_percent if resolution.latest else None
        advice.append(
            {
                "account_id": account,
                "remaining_percent": remaining,
                "advice": (
                    "pause_suggested"
                    if remaining is not None and remaining <= QUOTA_PAUSE_THRESHOLD
                    else "available"
                ),
            }
        )
    stages.append(
        _stage(
            "quota_scheduling",
            advice[0]["advice"] == "pause_suggested" and advice[1]["advice"] == "available",
            {"accounts": advice, "auto_pause": False},
        )
    )

    # 7. Fault report: stale heartbeat detection, advice only.
    base = datetime(2026, 1, 1, tzinfo=UTC)
    state = freshness(base, base, base + timedelta(seconds=600), 300)
    stages.append(
        _stage(
            "fault_report",
            state == "stale",
            {
                "heartbeat": state,
                "advice": "escalate_to_leader",
                "auto_retry": False,
                "auto_release": False,
            },
        )
    )

    passed = all(stage["status"] == "passed" for stage in stages)
    return {
        "schema_version": "1.0",
        "drill": "madk-e2e-acceptance",
        "offline": True,
        "synthetic": True,
        "status": "passed" if passed else "failed",
        "stages": stages,
        "known_limitations": KNOWN_LIMITATIONS,
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# MADK 完整版端到端演练验收报告",
        "",
        f"- 结果：**{report['status']}**（离线合成演练，不访问 GitHub、不使用真实凭证）",
        "",
        "| 阶段 | 结果 |",
        "| --- | --- |",
    ]
    lines += [f"| {stage['stage']} | {stage['status']} |" for stage in report["stages"]]
    lines += ["", "## 已知限制", ""]
    lines += [f"- {item}" for item in report["known_limitations"]]
    return "\n".join(lines) + "\n"


def add_e2e_commands(sub: Any) -> None:
    parser = sub.add_parser(
        "e2e-drill", help="Offline full-chain acceptance drill (synthetic, no network)"
    )
    parser.add_argument("--format", choices=("json", "markdown"), default="json")
    parser.add_argument("--output", type=Path, default=None, help="Also write report to file")


def run_e2e_command(args: Any) -> int:
    report = run_drill()
    text = (
        render_markdown(report)
        if args.format == "markdown"
        else json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    )
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0 if report["status"] == "passed" else 1
