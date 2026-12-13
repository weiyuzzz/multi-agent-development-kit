"""Inspect an interrupted assigned checkout without modifying or reclaiming it."""

import argparse
import hashlib
import json
import re
from pathlib import Path

from madk_core.assignment_inbox.identity import SHARED
from madk_core.candidate_check import REPO, _mapping_valid
from madk_core.candidate_check.__main__ import _load
from madk_core.intake_audit.__main__ import evaluate
from madk_core.intake_audit.__main__ import git as read_git
from madk_core.worker_triage import valid_scope

from .assigned import _source
from .git_checkout import CheckoutBlocked, git, verify_checkout

ACTIONS = {
    "marker_only": "仅发现准备标记。保留标记，核对原目标记录和中断位置。",
    "partial": "目标不完整。保留所有文件，人工核对克隆及分支切换进度。",
    "clean": "基线检出干净。请 Leader 复核原绑定、实时授权及执行位后决定是否继续。",
    "dirty": "存在未提交或未跟踪文件。保留现场，人工盘点并准备交接。",
    "local_commits": "存在基线后的本地提交，可能尚未推送。核对远端完整 SHA 后再交接。",
    "drift": "基线、分支或提交已漂移。保留现场并核对历史。",
    "project": "项目、仓库或分配不匹配。停止复用并核实来源。",
    "identity": "Worker 身份或映射不明，须核实原分配。",
    "unbound": "标记或原目标绑定证据不足。禁止据目录推断归属。",
    "unknown": "证据不全或读取期间发生变化。保留现场并人工复核。",
}


def _binding(args):
    mapping = _load(args.mapping)
    if not isinstance(mapping, dict) or mapping.get("worker_agent_id") != args.worker:
        return "identity"
    account = mapping.get("account")
    if not isinstance(account, str) or not valid_scope(account, args.issue, args.worker_id):
        return "identity"
    if (
        not _mapping_valid(mapping, account == SHARED)
        or mapping.get("worker_id") != args.worker_id
        or not isinstance(mapping["task_id"], str)
        or not re.fullmatch(rf"MADK-{args.issue}-R[1-9][0-9]*", mapping["task_id"])
    ):
        return "identity"
    if mapping.get("revision") != args.revision:
        return "drift"
    if (
        mapping.get("assignment_id") != args.assignment_id
        or mapping.get("issue_ref") != f"{REPO}#{args.issue}"
    ):
        return "project"
    audit = evaluate(args.project, args.revision, args.worker, args.assignment_id)
    if audit["status"] != "needs_live_check":
        return {
            "stale_revision": "drift",
            "wrong_worker": "identity",
            "assignment_scope_conflict": "project",
        }.get(audit["reason"], "unknown")
    spec = f"{args.revision}:.madk/assignments/{args.assignment_id}.json"
    packet = json.loads(read_git(args.project, "cat-file", "blob", spec))
    if any(
        packet.get(key) != mapping.get(key) for key in ("project_id", "assignment_id", "issue_ref")
    ):
        return "project"
    if packet["branch"] != args.branch or not re.fullmatch(
        r"feature/[A-Za-z0-9._/-]+", args.branch
    ):
        return "drift"
    key = hashlib.sha256(
        json.dumps([packet["project_id"], args.assignment_id]).encode()
    ).hexdigest()
    marker = args.marker
    if (
        marker.name != f"prepared-{key}"
        or marker.is_symlink()
        or not marker.is_file()
        or marker.stat().st_size != 40
        or not re.fullmatch("[0-9a-f]{40}", args.baseline)
        or marker.read_bytes() != args.baseline.encode("ascii")
    ):
        return "unbound"
    return None


def _inspect(args):
    problem = _binding(args)
    if problem:
        return problem
    target = args.destination
    if target.is_symlink():
        return "unbound"
    if not target.exists():
        return "marker_only"
    checkout = target / "repo"
    if not target.is_dir() or checkout.is_symlink() or not checkout.is_dir():
        return "partial"
    source = args.source.resolve(strict=True)
    try:
        _source(args, source)
    except CheckoutBlocked as exc:
        return (
            "drift"
            if str(exc) in ("branch_drift", "branch_missing", "已有分支，请人工核对")
            else "project"
        )
    if not args.confirm_binding:
        return "unbound"
    checkout = checkout.resolve(strict=True)
    if (checkout / ".git").is_symlink() or not (checkout / ".git" / "HEAD").is_file():
        return "partial"
    try:
        verify_checkout(checkout, source, args.branch, args.baseline)
        return "clean"
    except CheckoutBlocked as exc:
        reason = str(exc)
    if reason == "workspace_branch_changed":
        if (
            git(checkout, "symbolic-ref", "HEAD") == "refs/heads/main"
            and git(checkout, "rev-parse", "HEAD") == args.baseline
        ):
            return "partial"
        return "drift"
    if reason == "workspace_commit_changed":
        head = git(checkout, "rev-parse", "--verify", "HEAD")
        if git(checkout, "merge-base", args.baseline, head) != args.baseline:
            return "drift"
        try:
            verify_checkout(checkout, source, args.branch, head)
        except CheckoutBlocked as exc:
            return "dirty" if str(exc) == "workspace_dirty" else "unknown"
        return "local_commits"
    return {
        "workspace_dirty": "dirty",
        "workspace_source_changed": "project",
        "workspace_incomplete": "partial",
    }.get(reason, "unknown")


def recover(args):
    try:
        state = _inspect(args)
        if state in ("clean", "local_commits", "dirty") and _inspect(args) != state:
            state = "unknown"
    except (
        CheckoutBlocked,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        RecursionError,
        RuntimeError,
    ):
        state = "unknown"
    return {
        "state": state,
        "execution_authorized": False,
        "release_verified": False,
        "checklist": [
            ACTIONS[state],
            "保留原标记及工作区，核对未交付成果。",
            "确认已推送检查点和交接回执后，由 Leader 核实停工。",
        ],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("marker", "mapping", "project", "source", "destination"):
        parser.add_argument("--" + key, type=Path, required=True)
    for key in ("assignment-id", "revision", "worker", "branch", "baseline"):
        parser.add_argument("--" + key, required=True)
    parser.add_argument("--issue", type=int, required=True)
    parser.add_argument("--worker-id")
    parser.add_argument("--confirm-binding", action="store_true")
    result = recover(parser.parse_args(argv))
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["state"] == "clean" else 1


if __name__ == "__main__":
    raise SystemExit(main())
