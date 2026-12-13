"""Read back a single submission. Never push, publish or infer a release."""

import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import quote, urlencode

from madk_core import review_inbox as inbox
from madk_core.intake_preflight.git_checkout import CheckoutBlocked, git

MESSAGES = {
    "invalid": "仓库、分支、完整 SHA 或编号不符",
    "checkout": "检出根目录或来源仓库不符",
    "dirty": "工作树有未提交内容",
    "local_drift": "本地分支或 HEAD 漂移",
    "offline": "本地一致，远端未核",
    "missing_branch": "未发现同名远端分支",
    "unpushed": "本地提交领先远端，尚未推至该分支",
    "no_pr": "分支已推送，未找到 PR",
    "draft": "同仓草稿，仍需人工核对",
    "open": "同仓开放 PR，仍需人工核对",
    "closed": "已关闭历史",
    "ambiguous": "PR 不唯一或分页不完整",
    "drift": "远端分支、目标、PR 或回读版本不符",
    "rate_limited": "限流，停止查询，状态未知",
    "unknown": "证据不足，状态未知",
}


def _local(root, branch, head):
    if (
        root.is_symlink()
        or Path(git(root, "rev-parse", "--show-toplevel")).resolve() != root.resolve()
    ):
        return "checkout"
    git(root, "check-ref-format", "refs/heads/" + branch)
    for option in ([], ["--push"]):
        url = git(root, "remote", "get-url", *option, "--all", "origin")
        if not re.fullmatch(
            r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
            + re.escape(inbox.REPO)
            + r"(?:\.git)?/?",
            url,
        ):
            return "checkout"
    if (
        git(root, "branch", "--show-current") != branch
        or git(root, "rev-parse", "--verify", "HEAD^{commit}") != head
    ):
        return "local_drift"
    if git(root, "status", "--porcelain=v1", "--untracked-files=all", "--ignore-submodules=none"):
        return "dirty"
    return "clean"


def _tip(branch):
    rows, more = inbox._get("git/matching-refs/heads/" + quote(branch, safe="/"))
    if more or not isinstance(rows, list):
        raise inbox.Incomplete("invalid_page")
    hits = [row["object"] for row in rows if row["ref"] == "refs/heads/" + branch]
    if not hits:
        return None
    if (
        len(hits) != 1
        or hits[0]["type"] != "commit"
        or not re.fullmatch("[0-9a-f]{40}", hits[0]["sha"])
    ):
        raise inbox.Incomplete("invalid_ref")
    return hits[0]["sha"]


def _identity(pr):
    return (
        *inbox._identity(pr),
        pr["head"]["ref"],
        pr["head"]["repo"]["full_name"],
        pr["base"]["repo"]["full_name"],
    )


def _matches(branch):
    query = urlencode(
        {"state": "all", "head": inbox.REPO.split("/")[0] + ":" + branch, "per_page": 2, "page": 1}
    )
    rows, more = inbox._get("pulls?" + query)
    if not isinstance(rows, list):
        raise inbox.Incomplete("invalid_page")
    if more or len(rows) > 1:
        raise inbox.Incomplete("ambiguous")
    return _identity(rows[0]) if rows else None


def _remote(root, branch, head, number, result):
    tip = _tip(branch)
    match = _matches(branch)
    if match:
        actual = match[0]
        detail, more = inbox._get(f"pulls/{actual}")
        if more or _identity(detail) != match:
            return "drift"
    if _matches(branch) != match or _tip(branch) != tip:
        return "drift"
    result["branch_found"] = tip is not None
    result["remote_sha"] = tip
    if match:
        actual, sha, draft, target, state, ref, source, base = match
        if (
            number not in (None, actual)
            or ref != branch
            or source != inbox.REPO
            or base != inbox.REPO
            or target != "main"
            or state not in ("open", "closed")
        ):
            return "drift"
        result.update(pr=actual, pr_sha=sha, pr_state=state, draft=draft)
        if state == "closed" and sha == head and tip in (None, head):
            return "closed"
    if tip is None:
        return "missing_branch"
    if tip != head:
        if not match or match[1] == tip:
            try:
                if git(root, "merge-base", tip, head) == tip:
                    return "unpushed"
            except CheckoutBlocked:
                # A different remote tip is drift even without its local object.
                pass
        return "drift"
    if not match:
        return "no_pr" if number is None else "drift"
    if sha != head:
        return "drift"
    return "draft" if draft else "open"


def inspect(root, repository, branch, head, *, number=None, live=False):
    result = {
        "schema_version": 1,
        "mode": "live" if live else "offline",
        "local": "unknown",
        "branch_found": None,
        "remote_sha": None,
        "pr": None,
        "pr_sha": None,
        "pr_state": None,
        "draft": None,
        "delivery_verified": False,
        "release_verified": False,
    }
    status = "invalid"
    if (
        repository == inbox.REPO
        and re.fullmatch("[a-f0-9]{40}", head)
        and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._/-]{0,199}", branch)
        and branch != "main"
        and not "feature/48-team-delivery".startswith(branch)
        and (number is None or type(number) is int and 0 < number < 2**63)
    ):
        try:
            local = _local(root, branch, head)
            result["local"] = local
            status = local if local != "clean" else "offline"
            if live and local == "clean":
                status = _remote(root, branch, head, number, result)
                result["local"] = _local(root, branch, head)
                if result["local"] != "clean":
                    status = "local_drift"
        except inbox.Incomplete as exc:
            status = str(exc) if str(exc) in ("ambiguous", "rate_limited") else "unknown"
        except (
            CheckoutBlocked,
            OSError,
            ValueError,
            TypeError,
            KeyError,
            RecursionError,
            OverflowError,
        ):
            status = "unknown"
    result.update(status=status, message=MESSAGES[status])
    return result


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "参数无效，请核对输入。\n")


def main(argv=None):
    parser = Parser(description="提交前只读核对；写入结果不明时先回读，勿重复发布")
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--branch", required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--pr", type=int)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    result = inspect(
        args.checkout, args.repository, args.branch, args.sha, number=args.pr, live=args.live
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(result["message"])
        print(
            "远端 HEAD",
            result["remote_sha"] or "未核实",
            "PR",
            result["pr"] or "未核实",
            "PR HEAD",
            result["pr_sha"] or "未核实",
        )
        print("不证明交付或释放。写入结果不明时先回读，勿重复发布。")
    return 0 if result["status"] in ("draft", "open") else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
