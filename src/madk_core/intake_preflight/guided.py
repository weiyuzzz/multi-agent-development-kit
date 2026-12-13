"""Discover a single new assignment and interactively verify local preparation."""

import argparse
import sqlite3
from pathlib import Path

from madk_core.inbox_watch import WatchError, _exclusive
from madk_core.inbox_watch.intake import _round
from madk_core.inbox_watch.team import _scope
from madk_core.worker_triage import valid_scope

from .assigned import prepare, validate_cache
from .git_checkout import CheckoutBlocked


def run(args):
    selector = {"account": args.account, "issue": args.issue, "worker_id": args.worker_id}
    if not args.live or not valid_scope(**selector):
        raise CheckoutBlocked("请核对身份范围，并显式指定 --live。")
    validate_cache(args)
    owner, _ = _scope(args.cache_dir, args.account, [args.issue], args.worker_id)
    with _exclusive(owner):
        selected = []
        error = _round(args.cache_dir, owner, selector, selected=selected)
        if error or not selected:
            raise CheckoutBlocked("未确认唯一新首项，请复核扫描结果及历史回执。")
        key, brief = selected[0]
        args.comment_id = key[0]
        if not all(
            (
                args.mapping,
                args.project,
                args.revision,
                args.worker,
                args.branch,
                args.baseline,
                args.source,
                args.destination,
            )
        ):
            print(brief["task"], brief["url"], brief["version"])
            raise CheckoutBlocked(
                "请核实正式映射、项目版本、Worker、基线、分支、源及目标。用 assigned 按版本复查。"
            )

        def confirm(notice, mapping):
            print(notice["url"], notice["task"], notice["version"])
            print(
                "正式 Worker",
                mapping["worker_agent_id"],
                "分支",
                args.branch,
                "基线",
                args.baseline,
            )
            print("来源", args.source.resolve(), "目标", args.destination.resolve() / "repo")
            phrase = f"确认 {notice['task']} {args.comment_id}"
            if (
                input(f"已实时核实授权、身份及执行位无冲突，仅准备本地目录，请输入「{phrase}」\n")
                != phrase
            ):
                return False
            repeated = []
            error = _round(
                args.cache_dir, owner, selector, selected=repeated, expected=(key, brief)
            )
            if error or not repeated:
                raise CheckoutBlocked("确认后派单或回执发生变化，请重新核实。")
            return True

        print(prepare(args, confirm=confirm, expected=brief))
        print("工作区", args.destination.resolve() / "repo")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--account", required=True)
    parser.add_argument("--worker-id")
    parser.add_argument("--issue", type=int, required=True)
    parser.add_argument("--cache-dir", type=Path, required=True)
    parser.add_argument("--live", action="store_true")
    for name in ("worker", "baseline", "branch", "revision"):
        parser.add_argument("--" + name)
    for name in ("mapping", "project", "source", "destination"):
        parser.add_argument("--" + name, type=Path)
    args = parser.parse_args(argv)
    try:
        run(args)
    except (CheckoutBlocked, WatchError) as exc:
        print("仅诊断 ·", exc, "请人工核对后再继续。")
        return 1
    except (KeyboardInterrupt, EOFError):
        print("确认或准备中断，请保留现场。")
        return 130
    except (OSError, ValueError, TypeError, KeyError, RecursionError, sqlite3.Error):
        print("证据或目录不可用，请检查映射、固定版本及已有准备记录。")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
