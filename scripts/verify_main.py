"""Verify a GitHub PR against a freshly fetched main without executing PR code."""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path


def git(*args):
    return subprocess.check_output(
        ["git", "--no-replace-objects", *args], text=True, stderr=subprocess.PIPE, timeout=90
    ).strip()


def _oid(value):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{40}", value):
        raise ValueError("invalid commit identity")
    return value


def verify(payload, repository, main, *, fetch_head=False):
    """Accept closed event or REST pull response. Require the exact resulting tree."""
    pr = payload.get("pull_request", payload)
    n = pr["number"]
    if type(n) is not int or n < 1 or not repository:
        raise ValueError("invalid PR identity")
    if pr["state"] != "closed" or pr.get("merged") is not True:
        raise ValueError("PR is not merged")
    if pr["base"]["repo"]["full_name"] != repository or pr["base"]["ref"] != "main":
        raise ValueError("PR did not target this repository's main")
    head = _oid(pr["head"]["sha"])
    merged = _oid(pr["merge_commit_sha"])
    tip = _oid(main)
    try:
        git("merge-base", "--is-ancestor", merged, tip)
    except subprocess.CalledProcessError as exc:
        raise ValueError("merge not reachable from main") from exc
    parents = git("show", "-s", "--format=%P", merged).split()
    if not parents or len(parents) > 2 or (len(parents) == 2 and parents[1] != head):
        raise ValueError("unexpected integration parents")
    if len(parents) == 1 and fetch_head:
        # A squash may leave the original head unreachable from any branch.
        # Fetch only the numbered ref as objects, never check it out or run it.
        git("fetch", "--no-tags", "origin", f"refs/pull/{n}/head")
        if git("rev-parse", "FETCH_HEAD") != head:
            raise ValueError("PR ref changed")
    actual = _oid(git("rev-parse", merged + "^{tree}"))
    expected = _oid(git("merge-tree", "--write-tree", parents[0], head))
    if expected != actual:
        raise ValueError("main integration tree differs from expected content")
    return {"pr": n, "main": tip, "base": parents[0], "head": head, "merge": merged, "tree": actual}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("event", type=Path)
    p.add_argument("--repository", required=True)
    p.add_argument("--fetch-head", action="store_true", help="fetch a missing squash source")
    args = p.parse_args(argv)
    try:
        tip = git("rev-parse", "--verify", "refs/remotes/origin/main^{commit}")
        payload = json.loads(args.event.read_text(encoding="utf-8-sig"))
        print(json.dumps(verify(payload, args.repository, tip, fetch_head=args.fetch_head)))
    except ValueError as exc:
        print(f"Main verification failed: {exc}", file=sys.stderr)
        return 1
    except (KeyError, AttributeError, TypeError, OSError, subprocess.SubprocessError):
        print("Incomplete PR or Git evidence. Reconcile before closing.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
