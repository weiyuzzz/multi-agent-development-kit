"""Supervised local checkout of one pinned, operator-verified assignment."""

import argparse
import hashlib
import json
import re
from pathlib import Path

from madk_core.assignment_inbox import ENDPOINT, _page
from madk_core.assignment_inbox.identity import CLOUD
from madk_core.assignment_inbox.team import ACCOUNTS, inspect_team
from madk_core.candidate_check import REPO
from madk_core.candidate_check.__main__ import _load
from madk_core.intake_audit.__main__ import git as read_git
from madk_core.worker_brief import brief
from madk_core.worker_precheck import precheck
from madk_core.worker_triage import valid_scope

from .git_checkout import CheckoutBlocked, check_source, clone, git, verify_checkout


def _require(condition, reason):
    if not condition:
        raise CheckoutBlocked(reason)


def _notice(args):
    selector = {"account": args.account, "issue": args.issue, "worker_id": args.worker_id}
    _require(valid_scope(**selector), "身份范围不符")
    result = brief(
        args.cache_dir,
        args.account,
        args.issue,
        args.comment_id,
        worker_id=args.worker_id,
        live=args.live,
    )
    _require("brief" in result, result.get("reason", "公开派单待核"))
    return result["brief"]


def _packet(args, notice):
    _require(args.project and args.mapping and args.revision, "缺少可信映射或固定项目证据")
    mapping = _load(args.mapping)
    _require(
        isinstance(mapping, dict) and mapping.get("worker_agent_id") == args.worker,
        "正式 Worker 不符",
    )
    checked = precheck(
        args.cache_dir,
        args.account,
        args.issue,
        args.comment_id,
        worker_id=args.worker_id,
        mapping=mapping,
        project=args.project,
        revision=args.revision,
    )
    _require(
        checked["status"] == "needs_live_check"
        and checked["history_status"] == "single"
        and checked["notification_version"] == notice["version"]
        and mapping["task_id"] == notice["task"],
        "历史、版本或分配证据未通过",
    )
    spec = f"{args.revision}:.madk/assignments/{mapping['assignment_id']}.json"
    packet = json.loads(read_git(args.project, "cat-file", "blob", spec))
    _require(
        packet["branch"] == args.branch
        and packet["assignment_type"] == "active"
        and packet["preferred_worker_agent_id"] == args.worker
        and packet["issue_ref"] == f"{REPO}#{args.issue}"
        and not packet.get("dependencies"),
        "分支、依赖或正式分配不符",
    )
    return mapping


def _confirm_public_fields(args, notice):
    # Compare against explicit operator inputs. No Git argument comes from comment text.
    selected = []
    endpoint = ENDPOINT.replace("/52/", f"/{args.issue}/")

    def capture(page, deadline):
        rows, link = _page(page, deadline, endpoint)
        if isinstance(rows, list):
            selected.extend(
                row for row in rows if isinstance(row, dict) and row.get("id") == args.comment_id
            )
        return rows, link

    scan = inspect_team(
        args.cache_dir,
        account=args.account,
        issue=args.issue,
        worker_id=args.worker_id,
        live=True,
        reader=capture,
    )
    _require(not scan["error_code"] and len(selected) == 1, "公开评论无法复核")
    row = selected[0]
    lines = row["body"].splitlines()
    platform = "云 Codex 2" if args.worker_id == CLOUD else ACCOUNTS[args.account]
    prefix = f"指定 {platform} @{args.account}，Refs #{args.issue}。"
    if args.worker_id == CLOUD:
        prefix += "Worker ID cloud-codex-02。"
    fields = f"本轮 main 固定基线 `{args.baseline}`，分支 `{args.branch}`。"
    _require(
        row.get("updated_at") == notice["version"]
        and len(lines) > 1
        and lines[1].startswith(prefix + fields)
        and lines[1].count("固定基线") == 1
        and lines[1].count("分支 `") == 1,
        "公开基线、分支或版本不符",
    )


def _source(args, source):
    _require(re.fullmatch("[a-f0-9]{40}", args.baseline), "需要完整基线")
    _require(re.fullmatch(r"feature/[A-Za-z0-9._/-]+", args.branch), "分支范围不符")
    check_source(source, "main", args.baseline)
    git(source, "check-ref-format", "refs/heads/" + args.branch)
    _require(
        git(source, "config", "--local", "--get-all", "remote.origin.url")
        in (
            f"https://github.com/{REPO}.git",
            f"https://github.com/{REPO}",
            f"git@github.com:{REPO}.git",
        ),
        "本地来源不符",
    )
    _require(
        not git(
            source,
            "for-each-ref",
            "--format=%(refname)",
            "refs/heads/" + args.branch,
            "refs/remotes/origin/" + args.branch,
        ),
        "已有分支，请人工核对",
    )


def validate_cache(args):
    cache = args.cache_dir.resolve()
    for path in (args.source, args.destination, args.project):
        if path is not None:
            _require(not cache.is_relative_to(path.resolve()), "缓存须位于独立目录")


def prepare(args, *, confirm=None, expected=None):
    validate_cache(args)
    notice = _notice(args)
    _require(expected is None or notice == expected, "发现后派单已变化")
    _require("-F" not in notice["task"], "返工请复核原工作区")
    mapping = _packet(args, notice)
    source = args.source.resolve(strict=True)
    target = args.destination
    _require(not target.exists() and not target.is_symlink(), "目标已存在，保留现场")
    target = target.parent.resolve(strict=True) / target.name
    for root in (source, args.project.resolve(), args.cache_dir.resolve()):
        _require(not target.is_relative_to(root), "请使用独立目录")
    _source(args, source)
    _confirm_public_fields(args, notice)
    if confirm is not None:
        args.confirm_verified = confirm(notice, mapping)
    _require(args.confirm_verified, "待操作者确认实时授权、无冲突及仅准备本地工作区")
    _require(_notice(args) == notice and _packet(args, notice) == mapping, "派单已变化")
    _source(args, source)
    # Exclusive marker survives interruption. A second target cannot bypass it.
    key = hashlib.sha256(
        json.dumps([mapping["project_id"], mapping["assignment_id"]]).encode()
    ).hexdigest()
    with (args.cache_dir / f"prepared-{key}").open("x", encoding="ascii") as marker:
        marker.write(args.baseline)
    target.mkdir(mode=0o700)
    checkout = target / "repo"
    clone(source, checkout, "main")
    verify_checkout(checkout, source, "main", args.baseline)
    git(checkout, "switch", "-c", args.branch, args.baseline)
    verify_checkout(checkout, source, args.branch, args.baseline)
    _source(args, source)
    _require(
        _notice(args) == notice and _packet(args, notice) == mapping,
        "派单或项目证据变化，请保留现场",
    )
    return "本地工作区已准备，执行权仍须单独核实。"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("account", "worker", "baseline", "branch"):
        parser.add_argument("--" + key, required=True)
    parser.add_argument("--worker-id")
    parser.add_argument("--issue", type=int, required=True)
    parser.add_argument("--comment-id", type=int, required=True)
    for key in ("source", "destination", "cache-dir"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--project", type=Path)
    parser.add_argument("--mapping", type=Path)
    parser.add_argument("--revision")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--confirm-verified", action="store_true")
    args = parser.parse_args(argv)
    try:
        message = prepare(args)
    except CheckoutBlocked as exc:
        message = str(exc)
    except KeyboardInterrupt:
        print("已中断，保留现场。")
        return 130
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        message = "记录已存在或证据不可用，请人工核对现场。"
    else:
        print(message)
        return 0
    print("仅诊断 ·", message)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
